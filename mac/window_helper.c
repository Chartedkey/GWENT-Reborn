/* Fit the Unity window to the AppKit work area on its actual Wine monitor. */
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

struct WindowSearch { DWORD pid; HWND window; };

static BOOL CALLBACK find_unity(HWND window, LPARAM parameter) {
    struct WindowSearch *search = (struct WindowSearch *)parameter;
    DWORD pid;
    GetWindowThreadProcessId(window, &pid);
    if (pid != search->pid || !IsWindowVisible(window) || GetWindow(window, GW_OWNER)) return TRUE;
    wchar_t kind[64];
    if (!GetClassNameW(window, kind, 64) || wcscmp(kind, L"UnityWndClass")) return TRUE;
    search->window = window;
    return FALSE;
}

static BOOL near_edge(LONG actual, LONG expected) {
    return labs(actual - expected) <= 2;
}

static LONG configured_width(const wchar_t *key) {
    wchar_t text[16], *end;
    DWORD size = GetEnvironmentVariableW(key, text, _countof(text));
    if (!size || size >= _countof(text)) return 0;
    LONG value = wcstol(text, &end, 10);
    return !*end && value >= 320 && value <= 7680 ? value : 0;
}

static LONG scaled_inset(LONG inset, LONG actual, LONG logical) {
    return (LONG)(((LONGLONG)inset * actual + logical - 1) / logical);
}

static BOOL native_work_area(const wchar_t *areas, RECT monitor, LONG desktop, RECT *work) {
    const wchar_t *entry = areas;
    BOOL fallback = FALSE;
    while (*entry) {
        LONG rect[8];
        for (int i = 0; i < 8; ++i) {
            wchar_t *end;
            rect[i] = wcstol(entry, &end, 10);
            if (end == entry || rect[i] < -100000 || rect[i] > 100000 ||
                (i < 7 ? *end != L',' : (*end && *end != L';')))
                return FALSE;
            entry = *end ? end + 1 : end;
        }
        LONG logical_w = rect[2] - rect[0], logical_h = rect[3] - rect[1];
        LONG actual_w = monitor.right - monitor.left, actual_h = monitor.bottom - monitor.top;
        if (logical_w <= 0 || logical_h <= 0 || rect[4] < 0 || rect[5] < 0 || rect[6] < 0 || rect[7] < 0)
            return FALSE;
        // macdrv normally scales the desktop coordinate space uniformly in RetinaMode.
        for (LONG scale = 1; scale <= 2; ++scale) {
            if (!near_edge(monitor.left, rect[0] * scale) || !near_edge(monitor.top, rect[1] * scale))
                continue;
            BOOL exact = near_edge(actual_w, logical_w * scale) && near_edge(actual_h, logical_h * scale);
            LONG ref_w = desktop * scale, ref_h = desktop * 9 / 16 * scale;
            if (!exact && (!desktop || !near_edge(actual_w, ref_w) || !near_edge(actual_h, ref_h)))
                continue;
            RECT candidate = {
                monitor.left + scaled_inset(rect[4], actual_w, logical_w),
                monitor.top + scaled_inset(rect[5], actual_h, logical_h),
                monitor.right - scaled_inset(rect[6], actual_w, logical_w),
                monitor.bottom - scaled_inset(rect[7], actual_h, logical_h)
            };
            if (desktop) {
                candidate.right = min(candidate.right, monitor.left + ref_w);
                candidate.bottom = min(candidate.bottom, monitor.top + ref_h);
            }
            if (candidate.right <= candidate.left || candidate.bottom <= candidate.top) continue;
            *work = candidate;
            if (exact) return TRUE;
            fallback = TRUE;
        }
    }
    return fallback;
}

struct Frame {
    RECT outer, client;
};

static BOOL read_frame(HWND window, struct Frame *frame) {
    POINT corner = {0, 0};
    if (!GetWindowRect(window, &frame->outer) || !GetClientRect(window, &frame->client) ||
        !ClientToScreen(window, &corner)) return FALSE;
    OffsetRect(&frame->client, corner.x, corner.y);
    RECT inside;
    return IntersectRect(&inside, &frame->outer, &frame->client) && EqualRect(&inside, &frame->client);
}

static BOOL make_target(struct Frame frame, RECT work, RECT reserve, LONG manual, RECT *target, SIZE *size) {
    LONG trim_x = frame.outer.right - frame.outer.left - (frame.client.right - frame.client.left);
    LONG trim_y = frame.outer.bottom - frame.outer.top - (frame.client.bottom - frame.client.top);
    work.left += reserve.left;
    work.top += reserve.top;
    work.right -= reserve.right;
    work.bottom -= reserve.bottom;
    LONG units_x = (work.right - work.left - trim_x) / 16;
    LONG units_y = (work.bottom - work.top - trim_y) / 9;
    LONG units = min(units_x, units_y);
    if (manual) units = min(units, manual / 16);
    if (units <= 0 || trim_x < 0 || trim_y < 0) return FALSE;
    *size = (SIZE){units * 16, units * 9};
    LONG width = size->cx + trim_x, height = size->cy + trim_y;
    LONG x = work.left + (work.right - work.left - width) / 2;
    LONG y = work.top + (work.bottom - work.top - height) / 2;
    *target = (RECT){x, y, x + width, y + height};
    return TRUE;
}

static BOOL fitted(struct Frame frame, RECT work, SIZE desired) {
    LONG w = frame.client.right - frame.client.left, h = frame.client.bottom - frame.client.top;
    return frame.outer.left >= work.left && frame.outer.top >= work.top &&
           frame.outer.right <= work.right && frame.outer.bottom <= work.bottom &&
           near_edge(w, desired.cx) && near_edge(h, desired.cy) && labs(w * 9 - h * 16) <= 32;
}

static void reserve_overflow(RECT *reserve, RECT actual, RECT work) {
    // A window manager can move even a correctly sized request (e.g. clamp its top).
    // If moving it again would produce the same result, give its measured frame room.
    // Account for one 16:9 size increment lost to integer rounding.
    if (actual.left < work.left) reserve->left += work.left - actual.left + 16;
    if (actual.top < work.top) reserve->top += work.top - actual.top + 9;
    if (actual.right > work.right) reserve->right += actual.right - work.right + 16;
    if (actual.bottom > work.bottom) reserve->bottom += actual.bottom - work.bottom + 9;
}

static void log_frame(struct Frame frame) {
    fwprintf(stdout, L"Unity frame: %ld,%ld,%ld,%ld; client rect: %ld,%ld,%ld,%ld (%ldx%ld)\n",
             frame.outer.left, frame.outer.top, frame.outer.right, frame.outer.bottom,
             frame.client.left, frame.client.top, frame.client.right, frame.client.bottom,
             frame.client.right - frame.client.left, frame.client.bottom - frame.client.top);
}

static BOOL stabilize_window(HANDLE process, DWORD pid) {
    const LONG desktop = configured_width(L"REBORN_MAC_DESKTOP_WIDTH");
    const LONG manual = configured_width(L"REBORN_MAC_WINDOW_CLIENT_WIDTH");
    wchar_t areas[4096] = {0};
    if (GetEnvironmentVariableW(L"REBORN_MAC_WORK_AREAS", areas, _countof(areas)) >= _countof(areas))
        return FALSE;
    HWND current = NULL;
    RECT work = {0}, reserve = {0};
    struct Frame previous = {0};
    SIZE desired = {0};
    ULONGLONG first = 0, changed = 0;
    int attempts = 0;
    for (int tick = 0; tick < 200 && WaitForSingleObject(process, 150) == WAIT_TIMEOUT; ++tick) {
        struct WindowSearch search = {pid, NULL};
        EnumWindows(find_unity, (LPARAM)&search);
        HWND window = search.window;
        if (!window) continue;
        MONITORINFO area = {sizeof(area)};
        RECT visible;
        struct Frame frame;
        if (!GetMonitorInfoW(MonitorFromWindow(window, MONITOR_DEFAULTTONEAREST), &area) ||
            !native_work_area(areas, area.rcMonitor, desktop, &visible) || !read_frame(window, &frame))
            continue;
        ULONGLONG now = GetTickCount64();
        if (current != window || !EqualRect(&visible, &work)) {
            first = now;
            current = window;
            work = visible;
            reserve = (RECT){0};
            attempts = 0;
            fwprintf(stdout, L"AppKit work area: %ld,%ld,%ld,%ld; desktop override: %ld; window width: %ld\n",
                     work.left, work.top, work.right, work.bottom, desktop, manual);
        }
        if (!EqualRect(&frame.outer, &previous.outer) || !EqualRect(&frame.client, &previous.client)) {
            previous = frame;
            changed = now;
            continue;
        }
        if (now - changed < 600) continue;
        if (attempts && fitted(frame, work, desired)) {
            // Keep observing the startup window after the first fit. Unity can
            // restore its own geometry or replace the top-level window later.
            if (now - first >= 8000 && now - changed >= 1800) {
                log_frame(frame);
                return TRUE;
            }
            continue;
        }
        if (attempts >= 8) break;
        // Re-evaluate the exact insets after a settled placement. Ignore the
        // small startup window's initial location when computing this margin.
        if (attempts) reserve_overflow(&reserve, frame.outer, work);
        RECT target;
        if (!make_target(frame, work, reserve, manual, &target, &desired)) break;
        log_frame(frame);
        fwprintf(stdout, L"Requested frame: %ld,%ld,%ld,%ld; measured margins: %ld,%ld,%ld,%ld\n",
                 target.left, target.top, target.right, target.bottom,
                 reserve.left, reserve.top, reserve.right, reserve.bottom);
        if (!SetWindowPos(window, NULL, target.left, target.top, target.right - target.left, target.bottom - target.top,
                          SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS)) break;
        ++attempts;
        changed = now;
    }
    if (current) log_frame(previous);
    return FALSE;
}

static int geometry_regression(void) {
    const RECT work[] = {{0, 50, 3840, 1980}, {0, 50, 3690, 2160}};
    const struct Frame observed[] = {
        {{237, 77, 3603, 1999}, {240, 104, 3600, 1994}},
        {{1, 77, 3687, 2179}, {4, 104, 3684, 2174}}
    };
    for (int i = 0; i < 2; ++i) {
        RECT reserve = {0}, target;
        SIZE desired;
        if (!make_target(observed[i], work[i], reserve, 0, &target, &desired) ||
            fitted(observed[i], work[i], desired) || target.bottom > work[i].bottom) return 1;
        reserve_overflow(&reserve, observed[i].outer, work[i]);
        if (reserve.bottom != 28 || !make_target(observed[i], work[i], reserve, 0, &target, &desired)) return 2;
        // Model the reported late top clamp while keeping the observed trim.
        OffsetRect(&target, 0, max(0, 77 - target.top));
        struct Frame corrected = {target, {target.left + 3, target.top + 27, target.right - 3, target.bottom - 5}};
        if (!fitted(corrected, work[i], desired) || desired.cx * 9 != desired.cy * 16) return 3;
        fwprintf(stdout, L"PASS: M4 Dock %ls, corrected bottom %ld within %ld\n",
                 i ? L"right" : L"bottom", target.bottom, work[i].bottom);
    }
    RECT result;
    if (native_work_area(L"0,0,1800,1000,0,25,75,0", (RECT){0,0,3840,2160}, 0, &result) ||
        !native_work_area(L"0,0,1800,1000,0,25,75,0", (RECT){0,0,3840,2160}, 1920, &result) ||
        !EqualRect(&result, &(RECT){0,54,3680,2160})) return 4;
    RECT target;
    SIZE desired;
    if (!make_target(observed[0], work[0], (RECT){0}, 1280, &target, &desired) ||
        desired.cx != 1280 || desired.cy != 720) return 5;
    return 0;
}

int wmain(int argc, wchar_t **argv) {
    if (!SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2))
        SetProcessDPIAware();
    if (argc == 2 && !wcscmp(argv[1], L"--test-geometry")) return geometry_regression();
    if (argc < 2 || wcschr(argv[1], L'"')) return 2;
    wchar_t command[32768];
    int length = swprintf_s(command, _countof(command), L"\"%ls\"", argv[1]);
    if (length < 0) return 2;
    for (int i = 2; i < argc; ++i) {
        if (wcspbrk(argv[i], L" 	\"")) return 2;
        int added = swprintf_s(command + length, _countof(command) - length, L" %ls", argv[i]);
        if (added < 0) return 2;
        length += added;
    }
    STARTUPINFOW startup = { sizeof(startup) };
    PROCESS_INFORMATION process;
    if (!CreateProcessW(argv[1], command, NULL, NULL, FALSE, 0, NULL, NULL, &startup, &process)) {
        fwprintf(stderr, L"Could not launch Unity (Win32 error %lu).\n", GetLastError());
        return 3;
    }
    CloseHandle(process.hThread);
    if (stabilize_window(process.hProcess, process.dwProcessId))
        fwprintf(stdout, L"Maximized frame verified.\n");
    else
        fwprintf(stderr, L"Could not fit Unity to the reported AppKit work area.\n");
    fflush(stdout);
    DWORD result = 3;
    if (WaitForSingleObject(process.hProcess, INFINITE) == WAIT_OBJECT_0)
        GetExitCodeProcess(process.hProcess, &result);
    CloseHandle(process.hProcess);
    return (int)result;
}
