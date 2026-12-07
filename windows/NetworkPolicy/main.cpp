#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <fwpmu.h>
#include <sddl.h>
#include <array>
#include <cstdint>
#include <cwchar>
#include <cstring>
#include <string>
#include <iostream>
#include <vector>

constexpr GUID layerKey = {0xda64571c,0x24b8,0x43f8,{0xb7,0xd1,0x24,0xb4,0x8d,0xc0,0x11,0xfe}};
constexpr std::array<UINT16, 9> ports = {443,7777,8443,8444,8445,8446,8447,9977,39057};
constexpr auto label = L"GWENT: Reborn account isolation";

struct Engine {
    HANDLE value{};
    ~Engine() { if (value) FwpmEngineClose0(value); }
};
struct Local {
    void* value{};
    ~Local() { if (value) LocalFree(value); }
};
struct Allocated {
    void* value{};
    ~Allocated() { if (value) FwpmFreeMemory0(&value); }
};
static void check(DWORD error, const wchar_t* operation) {
    if (error != ERROR_SUCCESS) {
        std::wcerr << operation << L": 0x" << std::hex << error << L"\n";
        throw error;
    }
}
static GUID key(unsigned index) {
    GUID id = layerKey;
    id.Data1 += 1 + index;
    return id;
}
static bool same(const GUID& a, const GUID& b) { return InlineIsEqualGUID(a,b); }
static std::wstring currentSid() {
    HANDLE token{};
    if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &token))
        check(GetLastError(), L"Open token");
    DWORD size{};
    GetTokenInformation(token, TokenUser, nullptr, 0, &size);
    std::vector<BYTE> buffer(size);
    const auto ok = GetTokenInformation(token, TokenUser, buffer.data(), size, &size);
    const auto error = GetLastError();
    CloseHandle(token);
    if (!ok) check(error, L"Read token");
    Local sid;
    if (!ConvertSidToStringSidW(reinterpret_cast<TOKEN_USER*>(buffer.data())->User.Sid,
        reinterpret_cast<LPWSTR*>(&sid.value)))
        check(GetLastError(), L"Read SID");
    return static_cast<wchar_t*>(sid.value);
}

struct Rule {
    FWPM_FILTER0 filter{};
    std::array<FWPM_FILTER_CONDITION0,4> conditions{};
    FWP_BYTE_BLOB descriptor{};
    FWP_V4_ADDR_AND_MASK ipv4{0x7f000001, 0xffffffff};
    FWP_V6_ADDR_AND_MASK ipv6{};
    UINT8 rank;
    Rule(unsigned index, const GUID& layer, bool v6, bool inbound, UINT16 port, void* sd)
        : descriptor{GetSecurityDescriptorLength(sd), static_cast<BYTE*>(sd)}, rank(port ? 15 : 0) {
        ipv6.addr[15] = 1;
        ipv6.prefixLength = 128;
        filter.filterKey = key(index);
        filter.layerKey = layer;
        filter.subLayerKey = layerKey;
        filter.displayData.name = const_cast<wchar_t*>(label);
        filter.flags = FWPM_FILTER_FLAG_PERSISTENT | (port ? 0 : FWPM_FILTER_FLAG_CLEAR_ACTION_RIGHT);
        filter.weight.type = FWP_UINT8;
        filter.weight.uint8 = rank;
        filter.action.type = port ? FWP_ACTION_PERMIT : FWP_ACTION_BLOCK;
        filter.numFilterConditions = port ? 4 : 1;
        filter.filterCondition = conditions.data();
        conditions[0].fieldKey = FWPM_CONDITION_ALE_USER_ID;
        conditions[0].matchType = FWP_MATCH_EQUAL;
        conditions[0].conditionValue.type = FWP_SECURITY_DESCRIPTOR_TYPE;
        conditions[0].conditionValue.sd = &descriptor;
        if (!port) return;
        auto& ip = conditions[1];
        ip.fieldKey = FWPM_CONDITION_IP_REMOTE_ADDRESS;
        ip.matchType = FWP_MATCH_EQUAL;
        ip.conditionValue.type = v6 ? FWP_V6_ADDR_MASK : FWP_V4_ADDR_MASK;
        if (v6) ip.conditionValue.v6AddrMask = &ipv6;
        else ip.conditionValue.v4AddrMask = &ipv4;
        auto& number = conditions[2];
        number.fieldKey = inbound ? FWPM_CONDITION_IP_LOCAL_PORT : FWPM_CONDITION_IP_REMOTE_PORT;
        number.matchType = FWP_MATCH_EQUAL;
        number.conditionValue.type = FWP_UINT16;
        number.conditionValue.uint16 = port;
        auto& transport = conditions[3];
        transport.fieldKey = FWPM_CONDITION_IP_PROTOCOL;
        transport.matchType = FWP_MATCH_EQUAL;
        transport.conditionValue.type = FWP_UINT8;
        transport.conditionValue.uint8 = 6; // TCP. UDP has no permit.
    }
};

static bool equalCondition(const FWPM_FILTER_CONDITION0& a,const FWPM_FILTER_CONDITION0& b) {
    if (!same(a.fieldKey,b.fieldKey) || a.matchType != b.matchType ||
        a.conditionValue.type != b.conditionValue.type) return false;
    const auto& x = a.conditionValue;
    const auto& y = b.conditionValue;
    switch (x.type) {
    case FWP_UINT8: return x.uint8 == y.uint8;
    case FWP_UINT16: return x.uint16 == y.uint16;
    case FWP_V4_ADDR_MASK: return x.v4AddrMask->addr == y.v4AddrMask->addr && x.v4AddrMask->mask == y.v4AddrMask->mask;
    case FWP_V6_ADDR_MASK: return x.v6AddrMask->prefixLength == y.v6AddrMask->prefixLength &&
        memcmp(x.v6AddrMask->addr,y.v6AddrMask->addr,16) == 0;
    case FWP_SECURITY_DESCRIPTOR_TYPE: return x.sd->size == y.sd->size &&
        memcmp(x.sd->data,y.sd->data,x.sd->size) == 0;
    default: return false;
    }
}
static bool equalRule(const FWPM_FILTER0& a,const FWPM_FILTER0& b) {
    if (!same(a.layerKey,b.layerKey) || !same(a.subLayerKey,b.subLayerKey) ||
        a.action.type != b.action.type || a.weight.type != FWP_UINT8 || a.weight.uint8 != b.weight.uint8 ||
        (a.flags & (FWPM_FILTER_FLAG_PERSISTENT | FWPM_FILTER_FLAG_DISABLED | FWPM_FILTER_FLAG_CLEAR_ACTION_RIGHT)) != b.flags ||
        a.numFilterConditions != b.numFilterConditions) return false;
    for (UINT32 i=0; i<b.numFilterConditions; ++i) {
        unsigned count{};
        for (UINT32 j=0; j<a.numFilterConditions; ++j)
            count += equalCondition(a.filterCondition[j],b.filterCondition[i]) ? 1 : 0;
        if (count != 1) return false;
    }
    return true;
}

int wmain(int argc, wchar_t** argv) {
    if (argc < 2) return 2;
    const bool install = wcscmp(argv[1],L"install") == 0 && argc == 3;
    const bool remove = wcscmp(argv[1],L"remove") == 0 && argc == 2;
    const bool verify = wcscmp(argv[1],L"verify") == 0 && argc == 2;
    if (!install && !remove && !verify) return 2;
    Engine engine;
    bool transaction = false;
    try {
        auto own = currentSid();
        const auto* self = own.c_str();
        const auto* sid = install ? argv[2] : self;
        Local parsed;
        if (install && (wcsncmp(sid,L"S-1-5-21-",9) || !wcscmp(sid,self) ||
            !ConvertStringSidToSidW(sid,&parsed.value)))
            check(ERROR_INVALID_PARAMETER,L"Dedicated account SID required");
        std::wstring sddl = std::wstring(L"D:(A;;CC;;;") + sid + L")";
        Local identity;
        if (!ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl.c_str(),SDDL_REVISION_1,&identity.value,nullptr))
            check(GetLastError(),L"Build account condition");

        Local objectSecurity;
        if (install) {
            const auto acl = std::wstring(L"D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GR;;;") + sid + L")";
            if (!ConvertStringSecurityDescriptorToSecurityDescriptorW(acl.c_str(),SDDL_REVISION_1,&objectSecurity.value,nullptr))
                check(GetLastError(),L"Build WFP object ACL");
        }
        check(FwpmEngineOpen0(nullptr,RPC_C_AUTHN_WINNT,nullptr,nullptr,&engine.value),L"Open Windows Filtering Platform");
        if (!verify) {
            check(FwpmTransactionBegin0(engine.value,0),L"Begin WFP transaction");
            transaction = true;
        }
        FWPM_SUBLAYER0 sub{};
        sub.subLayerKey = layerKey;
        sub.displayData.name = const_cast<wchar_t*>(label);
        sub.flags = FWPM_SUBLAYER_FLAG_PERSISTENT;
        sub.weight = 0xe000;
        if (install)
            check(FwpmSubLayerAdd0(engine.value,&sub,objectSecurity.value),L"Install WFP sublayer");
        if (verify) {
            Allocated data;
            auto** installed = reinterpret_cast<FWPM_SUBLAYER0**>(&data.value);
            check(FwpmSubLayerGetByKey0(engine.value,&layerKey,installed),L"Read WFP sublayer");
            if ((*installed)->weight != sub.weight || (*installed)->flags != sub.flags)
                check(ERROR_INVALID_DATA,L"Unexpected WFP sublayer");
        }
        const GUID* layers[] = {
            &FWPM_LAYER_ALE_AUTH_CONNECT_V4,&FWPM_LAYER_ALE_AUTH_CONNECT_V6,
            &FWPM_LAYER_ALE_AUTH_RECV_ACCEPT_V4,&FWPM_LAYER_ALE_AUTH_RECV_ACCEPT_V6
        };
        unsigned index = 0;
        for (unsigned layer=0; layer<4; ++layer) {
            for (unsigned entry=0; entry<=ports.size(); ++entry) {
                Rule rule(index++,*layers[layer],layer%2 != 0,layer>=2,
                    entry ? ports[entry-1] : 0,identity.value);
                if (install)
                    check(FwpmFilterAdd0(engine.value,&rule.filter,objectSecurity.value,nullptr),L"Install WFP filter");
                if (remove) {
                    const auto error = FwpmFilterDeleteByKey0(engine.value,&rule.filter.filterKey);
                    if (error != FWP_E_FILTER_NOT_FOUND) check(error,L"Remove WFP filter");
                }
                if (verify) {
                    Allocated data;
                    auto** item = reinterpret_cast<FWPM_FILTER0**>(&data.value);
                    check(FwpmFilterGetByKey0(engine.value,&rule.filter.filterKey,item),L"Read WFP filter");
                    if (!equalRule(**item,rule.filter)) check(ERROR_INVALID_DATA,L"Unexpected WFP filter");
                }
            }
        }
        if (remove) {
            const auto error = FwpmSubLayerDeleteByKey0(engine.value,&layerKey);
            if (error != FWP_E_SUBLAYER_NOT_FOUND) check(error,L"Remove WFP sublayer");
        }
        if (transaction) {
            check(FwpmTransactionCommit0(engine.value),L"Commit WFP transaction");
            transaction = false;
        }
        return 0;
    } catch (DWORD) {
        if (transaction) FwpmTransactionAbort0(engine.value);
        return 1;
    }
}
