/* CI-only stand-in for a regular Unity top-level window. */
#define UNICODE
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

static RECT initial;
static ULONGLONG started;
static BOOL restored;
static LONG requested_width;

static LRESULT CALLBACK window_proc(HWND window, UINT message, WPARAM w, LPARAM l) {
    if (message == WM_TIMER) {
        ULONGLONG elapsed = GetTickCount64() - started;
        if (!restored && elapsed > 3500) {
            restored = TRUE;
            SetWindowPos(window, NULL, initial.left, initial.top, initial.right - initial.left,
                         initial.bottom - initial.top, SWP_NOZORDER | SWP_NOACTIVATE);
            return 0;
        }
        MONITORINFO area = { sizeof(area) };
        RECT outer, client;
        if (!GetMonitorInfoW(MonitorFromWindow(window, MONITOR_DEFAULTTONEAREST), &area) ||
            !GetWindowRect(window, &outer) || !GetClientRect(window, &client)) {
            PostQuitMessage(4);
            return 0;
        }
        // CI uses artificial Dock insets that are larger than the runner's.
        if (!EqualRect(&initial, &outer) && outer.left >= area.rcMonitor.left + 80 &&
            outer.right <= area.rcMonitor.right - 60 && outer.top >= area.rcMonitor.top + 27 &&
            outer.bottom <= area.rcMonitor.bottom - 100 && !IsZoomed(window) &&
            labs(client.right * 9 - client.bottom * 16) <= 32 &&
            (!requested_width || labs(client.right - requested_width) <= 2)) {
            if (restored && elapsed > 10500) PostQuitMessage(0);
        } else if (elapsed > 15000) {
            fwprintf(stderr, L"Unexpected fixture frame %ld,%ld,%ld,%ld, client %ldx%ld\n",
                     outer.left, outer.top, outer.right, outer.bottom, client.right, client.bottom);
            PostQuitMessage(5);
        }
        return 0;
    }
    return DefWindowProcW(window, message, w, l);
}

int wmain(int argc, wchar_t **argv) {
    if (!SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2))
        SetProcessDPIAware();
    if (argc == 2 && !wcscmp(argv[1], L"--print-ci-work-area")) {
        MONITORINFO area = { sizeof(area) };
        POINT origin = {0, 0};
        if (!GetMonitorInfoW(MonitorFromPoint(origin, MONITOR_DEFAULTTOPRIMARY), &area)) return 7;
        wprintf(L"%ld,%ld,%ld,%ld,80,27,60,100\n",
                area.rcMonitor.left, area.rcMonitor.top, area.rcMonitor.right, area.rcMonitor.bottom);
        return 0;
    }
    wchar_t width[16] = {0};
    GetEnvironmentVariableW(L"REBORN_MAC_WINDOW_CLIENT_WIDTH", width, _countof(width));
    requested_width = wcstol(width, NULL, 10);
    HINSTANCE instance = GetModuleHandleW(NULL);
    WNDCLASSW type = {0};
    type.lpfnWndProc = window_proc;
    type.hInstance = instance;
    type.lpszClassName = L"UnityWndClass";
    if (!RegisterClassW(&type)) return 2;
    HWND window = CreateWindowW(type.lpszClassName, L"Reborn test window",
        WS_OVERLAPPEDWINDOW | WS_VISIBLE, CW_USEDEFAULT, CW_USEDEFAULT, 480, 320, NULL, NULL, instance, NULL);
    started = GetTickCount64();
    if (!window || !GetWindowRect(window, &initial) || !SetTimer(window, 1, 75, NULL)) return 3;
    MSG message;
    int status;
    while ((status = GetMessageW(&message, NULL, 0, 0)) > 0) {
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    return status < 0 ? 6 : (int)message.wParam;
}
