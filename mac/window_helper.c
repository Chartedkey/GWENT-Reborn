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

static BOOL native_work_area(RECT monitor, RECT *work) {
    wchar_t areas[4096];
    DWORD size = GetEnvironmentVariableW(L"REBORN_MAC_WORK_AREAS", areas, _countof(areas));
    if (!size || size >= _countof(areas)) return FALSE;
    wchar_t *entry = areas;
    while (*entry) {
        LONG rect[8];
        for (int i = 0; i < 8; ++i) {
            wchar_t *end;
            rect[i] = wcstol(entry, &end, 10);
            if (end == entry || (rect[i] < -100000 || rect[i] > 100000) || (i < 7 ? *end != L',' : (*end && *end != L';')))
                return FALSE;
            entry = end;
            if (*entry) ++entry;
        }
        // macdrv scales the entire desktop coordinate space uniformly in
        // RetinaMode. Match its observed monitor; do not use panel pixels.
        for (LONG scale = 1; scale <= 2; ++scale) {
            if (!near_edge(monitor.left, rect[0] * scale) || !near_edge(monitor.top, rect[1] * scale) ||
                !near_edge(monitor.right, rect[2] * scale) || !near_edge(monitor.bottom, rect[3] * scale))
                continue;
            if (rect[4] < 0 || rect[5] < 0 || rect[6] < 0 || rect[7] < 0) return FALSE;
            *work = (RECT){ monitor.left + rect[4] * scale, monitor.top + rect[5] * scale,
                            monitor.right - rect[6] * scale, monitor.bottom - rect[7] * scale };
            fwprintf(stdout, L"AppKit work area: %ld,%ld,%ld,%ld (Wine scale %ld)\n",
                     work->left, work->top, work->right, work->bottom, scale);
            return work->right > work->left && work->bottom > work->top;
        }
    }
    return FALSE;
}

static BOOL client_rect(HWND window, RECT *client) {
    POINT corner = {0, 0};
    if (!GetClientRect(window, client) || !ClientToScreen(window, &corner)) return FALSE;
    OffsetRect(client, corner.x, corner.y);
    return client->right > client->left && client->bottom > client->top;
}

static BOOL fit_window(HWND window, RECT *work, RECT *target) {
    MONITORINFO area = { sizeof(area) };
    RECT outer, client;
    if (!GetMonitorInfoW(MonitorFromWindow(window, MONITOR_DEFAULTTONEAREST), &area) ||
        !native_work_area(area.rcMonitor, work) ||
        !GetWindowRect(window, &outer) || !client_rect(window, &client))
        return FALSE;
    LONG trim_x = (outer.right - outer.left) - (client.right - client.left);
    LONG trim_y = (outer.bottom - outer.top) - (client.bottom - client.top);
    LONG units_x = (work->right - work->left - trim_x) / 16;
    LONG units_y = (work->bottom - work->top - trim_y) / 9;
    LONG units = min(units_x, units_y);
    if (units <= 0 || trim_x < 0 || trim_y < 0) return FALSE;
    LONG width = units * 16 + trim_x;
    LONG height = units * 9 + trim_y;
    LONG x = work->left + (work->right - work->left - width) / 2;
    LONG y = work->top + (work->bottom - work->top - height) / 2;
    *target = (RECT){x, y, x + width, y + height};
    return SetWindowPos(window, NULL, x, y, width, height, SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS);
}

static BOOL fitted(HWND window, RECT work, RECT target) {
    RECT outer, client;
    if (!GetWindowRect(window, &outer) || !client_rect(window, &client)) return FALSE;
    fwprintf(stdout, L"Unity frame: %ld,%ld,%ld,%ld; client: %ldx%ld\n",
             outer.left, outer.top, outer.right, outer.bottom,
             client.right - client.left, client.bottom - client.top);
    return outer.left >= work.left && outer.top >= work.top && outer.right <= work.right &&
           outer.bottom <= work.bottom && near_edge(outer.left, target.left) && near_edge(outer.top, target.top) &&
           near_edge(outer.right, target.right) && near_edge(outer.bottom, target.bottom) &&
           labs((client.right - client.left) * 9 - (client.bottom - client.top) * 16) <= 32;
}

int wmain(int argc, wchar_t **argv) {
    if (!SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2))
        SetProcessDPIAware();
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
    struct WindowSearch search = { process.dwProcessId, NULL };
    for (int tick = 0; tick < 300 && WaitForSingleObject(process.hProcess, 100) == WAIT_TIMEOUT; ++tick) {
        if (!search.window) EnumWindows(find_unity, (LPARAM)&search);
        if (!search.window) continue;
        if (WaitForSingleObject(process.hProcess, 500) != WAIT_TIMEOUT) break;
        if (!IsWindow(search.window)) { search.window = NULL; continue; }
        BOOL ok = FALSE;
        for (int attempt = 0; attempt < 3; ++attempt) {
            RECT work, target;
            if (!fit_window(search.window, &work, &target)) break;
            if (WaitForSingleObject(process.hProcess, 400) != WAIT_TIMEOUT) break;
            if (fitted(search.window, work, target)) {
                ok = TRUE;
                break;
            }
        }
        fwprintf(ok ? stdout : stderr, ok ? L"Maximized frame verified.\n" :
                 L"Could not fit Unity to the reported AppKit work area.\n");
        fflush(stdout);
        break;
    }
    if (!search.window) fwprintf(stderr, L"Unity window was not found for maximization.\n");
    DWORD result = 3;
    if (WaitForSingleObject(process.hProcess, INFINITE) == WAIT_OBJECT_0)
        GetExitCodeProcess(process.hProcess, &result);
    CloseHandle(process.hProcess);
    return (int)result;
}
