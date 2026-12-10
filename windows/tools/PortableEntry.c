#define UNICODE
#define _UNICODE
#include <windows.h>
#include <strsafe.h>
#include <wchar.h>

#ifndef REBORN_VERSION
#error REBORN_VERSION is required
#endif
#define WIDE_LITERAL_(value) L##value
#define WIDE_LITERAL(value) WIDE_LITERAL_(value)

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, LPWSTR arguments, int show)
{
    wchar_t current[MAX_PATH];
    wchar_t target[MAX_PATH];
    wchar_t command[32767];
    STARTUPINFOW startup = { 0 };
    PROCESS_INFORMATION process = { 0 };
    DWORD code = 1;
    (void)instance;
    (void)previous;
    (void)show;
    SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32);
    DWORD length = GetModuleFileNameW(NULL, current, ARRAYSIZE(current));
    if (!length || length >= ARRAYSIZE(current))
        goto failure;
    wchar_t *separator = wcsrchr(current, L'\\');
    if (!separator)
        goto failure;
    *separator = L'\0';
    if (FAILED(StringCchCatW(current, ARRAYSIZE(current), L"\\Core\\Windows\\" WIDE_LITERAL(REBORN_VERSION))) ||
        FAILED(StringCchPrintfW(target, ARRAYSIZE(target), L"%s\\GWENT-Reborn.exe", current)) ||
        FAILED(StringCchPrintfW(command, ARRAYSIZE(command), L"\"%s\" %s", target, arguments)))
        goto failure;

    // Reject redirected executables and directory junctions before crossing the
    // entry point boundary. The managed launcher revalidates the package.
    DWORD attributes = GetFileAttributesW(target);
    if (attributes == INVALID_FILE_ATTRIBUTES || (attributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)))
        goto failure;
    wchar_t parents[MAX_PATH];
    if (FAILED(StringCchCopyW(parents, ARRAYSIZE(parents), current)))
        goto failure;
    for (wchar_t *tail = parents + wcslen(parents); tail > parents + 3; ) {
        attributes = GetFileAttributesW(parents);
        if (attributes == INVALID_FILE_ATTRIBUTES || !(attributes & FILE_ATTRIBUTE_DIRECTORY) ||
            (attributes & FILE_ATTRIBUTE_REPARSE_POINT))
            goto failure;
        tail = wcsrchr(parents, L'\\');
        if (!tail || tail <= parents + 2)
            break;
        *tail = L'\0';
    }

    startup.cb = sizeof(startup);
    if (!CreateProcessW(target, command, NULL, NULL, FALSE, 0, NULL, current, &startup, &process))
        goto failure;
    CloseHandle(process.hThread);
    WaitForSingleObject(process.hProcess, INFINITE);
    GetExitCodeProcess(process.hProcess, &code);
    CloseHandle(process.hProcess);
    return (int)code;

failure:
    if (!*arguments)
        MessageBoxW(NULL, L"Open GWENT Reborn.exe from a complete, locally extracted portable folder.",
                    L"GWENT Reborn", MB_OK | MB_ICONERROR);
    return 2;
}
