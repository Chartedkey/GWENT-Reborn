#define _WIN32_WINNT 0x0601
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <stdio.h>
#include <wchar.h>

typedef int (*Install)(const wchar_t *, const wchar_t *, const wchar_t *, const wchar_t *);

static int check_resolution(void)
{
    ADDRINFOA hints = {0}, *answer = NULL;
    hints.ai_family = AF_INET;
    if (getaddrinfo("auth.gog.com", "443", &hints, &answer) || !answer) return 1;
    const struct sockaddr_in *address = (const struct sockaddr_in *)answer->ai_addr;
    int routed = address->sin_addr.s_addr == htonl(INADDR_LOOPBACK);
    freeaddrinfo(answer);
    if (!routed) return 2;
    if (getaddrinfo("example.invalid", "443", &hints, &answer) != EAI_NONAME) return 3;
    return 0;
}

static int check_connection(void)
{
    struct sockaddr_in addr = {0};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(443);
    InetPtonA(AF_INET, "192.0.2.1", &addr.sin_addr);
    SOCKET blocked = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    int status = connect(blocked, (struct sockaddr *)&addr, sizeof addr);
    int error = WSAGetLastError();
    closesocket(blocked);
    if (status != SOCKET_ERROR || error != WSAEACCES) return 4;
    SOCKET udp = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    status = sendto(udp, "x", 1, 0, (struct sockaddr *)&addr, sizeof addr);
    error = WSAGetLastError();
    closesocket(udp);
    if (status != SOCKET_ERROR || error != WSAEACCES) return 5;

    SOCKET server = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    SOCKET client = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = 0;
    int size = sizeof addr;
    int ok = bind(server, (struct sockaddr *)&addr, size) == 0 &&
             listen(server, 1) == 0 && getsockname(server, (struct sockaddr *)&addr, &size) == 0 &&
             connect(client, (struct sockaddr *)&addr, size) == 0;
    closesocket(client);
    closesocket(server);
    return ok ? 0 : 6;
}

int wmain(int argc, wchar_t **argv)
{
    WSADATA data;
    if (argc != 3 || WSAStartup(MAKEWORD(2, 2), &data)) return 10;
    wchar_t dir[MAX_PATH];
    if (!GetModuleFileNameW(NULL, dir, MAX_PATH)) return 11;
    *wcsrchr(dir, L'\\') = 0;
    HMODULE library = LoadLibraryW(argv[1]);
    if (!library) return 12;
    Install install = (Install)GetProcAddress(library, "session_net_install");
    if (!install || install(argv[2], dir, NULL, NULL) <= 0) return 13;
    int error = check_resolution();
    if (!error) error = check_connection();
    if (error) printf("FAIL: client network probe %d\n", error);
    else puts("PASS: client network hooks routed GOG locally, rejected unknown DNS and blocked non-loopback TCP/UDP.");
    return error;
}
