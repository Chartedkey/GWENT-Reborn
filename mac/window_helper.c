/* Wine runs this wrapper only for maximized games. It uses macdrv's Win32
 * monitor work area, which excludes the menu bar and Dock and handles Retina. */
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <stdio.h>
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

int wmain(int argc, wchar_t **argv) {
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
        MONITORINFO area = { sizeof(area) };
        if (GetMonitorInfoW(MonitorFromWindow(search.window, MONITOR_DEFAULTTONEAREST), &area)) {
            ShowWindowAsync(search.window, SW_MAXIMIZE);
            fwprintf(stdout, L"Wine work area: %ld,%ld–%ld,%ld\n",
                     area.rcWork.left, area.rcWork.top, area.rcWork.right, area.rcWork.bottom);
        }
        break;
    }
    if (!search.window) fwprintf(stderr, L"Unity window was not found for maximization.\n");
    DWORD result = 3;
    if (WaitForSingleObject(process.hProcess, INFINITE) == WAIT_OBJECT_0)
        GetExitCodeProcess(process.hProcess, &result);
    CloseHandle(process.hProcess);
    return (int)result;
}
