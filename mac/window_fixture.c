/* CI-only stand-in for a regular Unity top-level window. */
#define UNICODE
#include <windows.h>
#include <stdio.h>

static LRESULT CALLBACK window_proc(HWND window, UINT message, WPARAM w, LPARAM l) {
    if (message == WM_TIMER) {
        if (IsZoomed(window)) {
            MONITORINFO area = { sizeof(area) };
            RECT client;
            POINT corner = {0, 0};
            GetClientRect(window, &client);
            ClientToScreen(window, &corner);
            if (!GetMonitorInfoW(MonitorFromWindow(window, MONITOR_DEFAULTTONEAREST), &area) ||
                corner.x < area.rcWork.left || corner.y < area.rcWork.top ||
                corner.x + client.right > area.rcWork.right || corner.y + client.bottom > area.rcWork.bottom)
                PostQuitMessage(4);
            else
                PostQuitMessage(0);
        } else if (GetTickCount64() - w > 8000) {
            PostQuitMessage(5);
        }
        return 0;
    }
    return DefWindowProcW(window, message, w, l);
}

int wmain(void) {
    HINSTANCE instance = GetModuleHandleW(NULL);
    WNDCLASSW type = {0};
    type.lpfnWndProc = window_proc;
    type.hInstance = instance;
    type.lpszClassName = L"UnityWndClass";
    if (!RegisterClassW(&type)) return 2;
    HWND window = CreateWindowW(type.lpszClassName, L"Reborn test window",
        WS_OVERLAPPEDWINDOW | WS_VISIBLE, CW_USEDEFAULT, CW_USEDEFAULT, 480, 320, NULL, NULL, instance, NULL);
    if (!window || !SetTimer(window, (UINT_PTR)GetTickCount64(), 75, NULL)) return 3;
    MSG message;
    int status;
    while ((status = GetMessageW(&message, NULL, 0, 0)) > 0) {
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    return status < 0 ? 6 : (int)message.wParam;
}
