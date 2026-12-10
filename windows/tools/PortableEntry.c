#define UNICODE
#define _UNICODE
#include <windows.h>
#include <strsafe.h>
#include <wchar.h>
#include <string.h>

#ifndef REBORN_STORAGE_B2
#ifndef REBORN_VERSION
#error REBORN_VERSION is required
#endif
#define WIDE_LITERAL_(value) L##value
#define WIDE_LITERAL(value) WIDE_LITERAL_(value)
#else
static BOOL number(const char **cursor)
{
    const char *start = *cursor;
    while (**cursor >= '0' && **cursor <= '9')
        ++*cursor;
    return *cursor > start && *cursor - start <= 10 &&
           (*start != '0' || *cursor - start == 1);
}

static BOOL read_version(const wchar_t *root, wchar_t *version, size_t capacity, BOOL previous_version)
{
    wchar_t file[MAX_PATH];
    char data[257];
    DWORD size;
    if (FAILED(StringCchPrintfW(file, ARRAYSIZE(file), L"%s\\Core\\active-version", root)))
        return FALSE;
    HANDLE handle = CreateFileW(file, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE,
        NULL, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, NULL);
    if (handle == INVALID_HANDLE_VALUE)
        return FALSE;
    BY_HANDLE_FILE_INFORMATION info;
    BOOL ok = GetFileInformationByHandle(handle, &info) &&
        !(info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) &&
        ReadFile(handle, data, sizeof(data), &size, NULL);
    CloseHandle(handle);
    if (!ok || size >= sizeof(data))
        return FALSE;
    data[size] = '\0';
    const char *start = data;
    if (previous_version) {
        start = strchr(start, '\n');
        if (!start) return FALSE;
        start = strchr(start + 1, '\n');
        if (!start) return FALSE;
        ++start;
    }
    const char *end = start;
    if (!number(&end) || *end++ != '.' || !number(&end) || *end++ != '.' || !number(&end))
        return FALSE;
    if (strncmp(end, "-test.", 6) == 0) {
        end += 6;
        if (*end == '0' || !number(&end))
            return FALSE;
    }
    if (*end != '\n' || (size_t)(end - start) >= capacity)
        return FALSE;
    for (size_t i = 0; i < (size_t)(end - start); ++i)
        version[i] = (wchar_t)start[i];
    version[end - start] = L'\0';
    return TRUE;
}
#endif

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
#ifdef REBORN_STORAGE_B2
    wchar_t version[48];
    if (!read_version(current, version, ARRAYSIZE(version), wcscmp(arguments, L"--storage-recover") == 0))
        goto failure;
    if (FAILED(StringCchCatW(current, ARRAYSIZE(current), L"\\Core\\Windows\\")) ||
        FAILED(StringCchCatW(current, ARRAYSIZE(current), version)))
        goto failure;
#else
    if (FAILED(StringCchCatW(current, ARRAYSIZE(current), L"\\Core\\Windows\\" WIDE_LITERAL(REBORN_VERSION)))) goto failure;
#endif
    if (FAILED(StringCchPrintfW(target, ARRAYSIZE(target), L"%s\\GWENT-Reborn.exe", current)) ||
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
#ifdef REBORN_STORAGE_B2
    if (code != 0 && !*arguments &&
        MessageBoxW(NULL, L"Restore the previous verified launcher version?", L"GWENT Reborn",
                    MB_YESNO | MB_ICONWARNING) == IDYES) {
        int result = wWinMain(instance, previous, L"--storage-recover", show);
        if (!result) MessageBoxW(NULL, L"Open GWENT Reborn.exe again.", L"GWENT Reborn", MB_OK);
        else MessageBoxW(NULL, L"No previous version could be restored.", L"GWENT Reborn", MB_OK | MB_ICONERROR);
    }
#endif
    return (int)code;

failure:
    if (!*arguments)
        MessageBoxW(NULL, L"Open GWENT Reborn.exe from a complete, locally extracted portable folder.",
                    L"GWENT Reborn", MB_OK | MB_ICONERROR);
    return 2;
}
