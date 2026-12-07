/* Restrict the Winsock entry points covered by the existing client module
 * hooks. This is process-local hardening, not an operating-system firewall. */
static int loopback_address(const struct sockaddr *address, int size)
{
    if (!address || size < (int)sizeof(address->sa_family)) return 0;
    if (address->sa_family == AF_INET && size >= (int)sizeof(struct sockaddr_in)) {
        const struct sockaddr_in *v4 = (const struct sockaddr_in *)address;
        return (ntohl(v4->sin_addr.s_addr) >> 24) == 127;
    }
    if (address->sa_family == AF_INET6 && size >= (int)sizeof(struct sockaddr_in6)) {
        const struct sockaddr_in6 *v6 = (const struct sockaddr_in6 *)address;
        return IN6_IS_ADDR_LOOPBACK(&v6->sin6_addr) ||
            (IN6_IS_ADDR_V4MAPPED(&v6->sin6_addr) && v6->sin6_addr.u.Byte[12] == 127);
    }
    return 0;
}

static int local_literal_a(PCSTR name)
{
    struct sockaddr_in v4 = {0};
    struct sockaddr_in6 v6 = {0};
    v4.sin_family = AF_INET;
    v6.sin6_family = AF_INET6;
    return (InetPtonA(AF_INET, name, &v4.sin_addr) == 1 &&
            loopback_address((const struct sockaddr *)&v4, sizeof v4)) ||
           (InetPtonA(AF_INET6, name, &v6.sin6_addr) == 1 &&
            loopback_address((const struct sockaddr *)&v6, sizeof v6));
}

static int local_literal_w(PCWSTR name)
{
    char text[64];
    return WideCharToMultiByte(CP_UTF8, 0, name, -1, text, sizeof text, NULL, NULL) > 0 &&
           local_literal_a(text);
}

typedef int (WSAAPI *connect_fn)(SOCKET, const struct sockaddr *, int);
typedef int (WSAAPI *WSAConnect_fn)(SOCKET, const struct sockaddr *, int, LPWSABUF, LPWSABUF, LPQOS, LPQOS);
typedef int (WSAAPI *sendto_fn)(SOCKET, const char *, int, int, const struct sockaddr *, int);
typedef int (WSAAPI *WSASendTo_fn)(SOCKET, LPWSABUF, DWORD, LPDWORD, DWORD, const struct sockaddr *, int,
                                  LPWSAOVERLAPPED, LPWSAOVERLAPPED_COMPLETION_ROUTINE);
static connect_fn real_connect;
static WSAConnect_fn real_WSAConnect;
static sendto_fn real_sendto;
static WSASendTo_fn real_WSASendTo;

static int reject_socket(void)
{
    WSASetLastError(WSAEACCES);
    return SOCKET_ERROR;
}

static int WSAAPI hook_connect(SOCKET s, const struct sockaddr *addr, int size)
{
    return loopback_address(addr, size) ? real_connect(s, addr, size) : reject_socket();
}

static int WSAAPI hook_WSAConnect(SOCKET s, const struct sockaddr *addr, int size,
                                LPWSABUF caller, LPWSABUF callee, LPQOS send, LPQOS recv)
{
    return loopback_address(addr, size) ? real_WSAConnect(s, addr, size, caller, callee, send, recv) : reject_socket();
}

static int WSAAPI hook_sendto(SOCKET s, const char *data, int count, int flags, const struct sockaddr *addr, int size)
{
    return !addr || loopback_address(addr, size)
        ? real_sendto(s, data, count, flags, addr, size) : reject_socket();
}

static int WSAAPI hook_WSASendTo(SOCKET s, LPWSABUF buffers, DWORD count, LPDWORD written, DWORD flags,
                               const struct sockaddr *addr, int size, LPWSAOVERLAPPED overlapped,
                               LPWSAOVERLAPPED_COMPLETION_ROUTINE completed)
{
    return !addr || loopback_address(addr, size)
        ? real_WSASendTo(s, buffers, count, written, flags, addr, size, overlapped, completed) : reject_socket();
}
