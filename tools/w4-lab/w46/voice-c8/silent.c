// Standalone Wine / WinMM check. Silent data only, no game or recorded audio.
#include <windows.h>
#include <mmsystem.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

static int play(int stop) {
    WAVEFORMATEX fmt = {WAVE_FORMAT_PCM, 2, 48000, 192000, 4, 16, 0};
    static char silence[19200];
    WAVEHDR h = {0};
    h.lpData = silence;
    h.dwBufferLength = sizeof(silence);
    HWAVEOUT out = NULL;
    MMRESULT err = waveOutOpen(&out, WAVE_MAPPER, &fmt, 0, 0, CALLBACK_NULL);
    printf("open=%u device_count=%u\n", err, waveOutGetNumDevs());
    if (err != MMSYSERR_NOERROR) return 20;
    if (waveOutPrepareHeader(out, &h, sizeof(h))) return 21;
    if (waveOutWrite(out, &h, sizeof(h))) return 22;
    if (stop && waveOutReset(out)) return 23;
    for (int i=0; i<200 && !(h.dwFlags & WHDR_DONE); ++i) Sleep(20);
    if (!(h.dwFlags & WHDR_DONE)) return 24;
    if (waveOutUnprepareHeader(out, &h, sizeof(h))) return 25;
    if (waveOutClose(out)) return 26;
    printf("completed reset=%d\n", stop);
    return 0;
}
int main(void) {
    WCHAR path[1024];
    UINT drive=GetDriveTypeW(L"Z:\\");
    MEMORYSTATUSEX stats = {0};
    stats.dwLength=sizeof(stats);
    if (!GlobalMemoryStatusEx(&stats)) return 10;
    printf("drive_type=%u total_MiB=%llu free_MiB=%llu\n",drive,
        stats.ullTotalPhys>>20,stats.ullAvailPhys>>20);
    DWORD length=GetEnvironmentVariableW(L"REBORN_VOICE_C11_PACK",path,1024);
    if (!length || length>=1024) return 11;
    if (length + 6 >= 1024) return 11;
    wcscat(path, L"\\MODE");
    HANDLE file=CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file==INVALID_HANDLE_VALUE) return 14;
    char data[20];
    DWORD read=0;
    BOOL valid=ReadFile(file,data,sizeof(data),&read,NULL);
    CloseHandle(file);
    if (!valid || read!=14 || memcmp(data,"collection-ru\n",14)) return 15;
    for (;;) {
        DWORD flags=GetFileAttributesW(path);
        if (flags==INVALID_FILE_ATTRIBUTES || (flags & FILE_ATTRIBUTE_REPARSE_POINT)) return 12;
        WCHAR *sep=wcsrchr(path,L'\\');
        if(!sep || sep-path<=2) break;
        *sep=0;
    }
    puts("UTF-16 marker path and parents OK");
    fflush(stdout);
    int first=play(0);
    if (first==20) { puts("Playback unverified. Output could not be opened."); return drive==DRIVE_FIXED && waveOutGetNumDevs()==0 ? 0:20; }
    if (first) return first;
    int second=play(1);
    return second ? second : drive==DRIVE_FIXED?0:13;
}
