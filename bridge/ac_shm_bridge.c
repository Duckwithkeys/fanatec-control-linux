/*
 * ac_shm_bridge.c — Tiny Windows/Proton bridge that reads Assetto Corsa EVO
 * (Local\acevo_pmf_*) and Assetto Corsa / Assetto Corsa Rally (Local\acpmf_*)
 * shared memory and forwards 96-byte OutGauge UDP packets to 127.0.0.1:4444.
 *
 * Compile:
 *   x86_64-w64-mingw32-gcc -O2 -s -mwindows ac_shm_bridge.c -o ac_shm_bridge.exe -lws2_32
 */

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winsock2.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#pragma pack(push, 4)
typedef struct {
    int32_t packetId;
    float   gas;
    float   brake;
    float   fuel;
    int32_t gear;      /* 0=R, 1=N, 2=1st, ... */
    int32_t rpms;
    float   steerAngle;
    float   speedKmh;
} AcPhysicsHeader;
#pragma pack(pop)

/* Standard 96-byte OutGauge UDP packet expected by Fanatec Control Linux */
#pragma pack(push, 1)
typedef struct {
    uint32_t time_ms;
    char     car[4];
    uint16_t flags;
    uint8_t  gear;
    uint8_t  plid;
    float    speed_ms;
    float    rpm;
    float    turbo;
    float    engTemp;
    float    fuel;
    float    oilPressure;
    float    oilTemp;
    uint32_t dashLights;
    uint32_t showLights;
    float    throttle;
    float    brake;
    float    clutch;
    char     display1[16];
    char     display2[16];
    int32_t  id;
} OutGaugePacket;
#pragma pack(pop)

/* Offsets in SPageFilePhysics (same 800-byte layout for AC EVO & AC Rally) */
#define OFF_TC          368  /* float tc (intervention 0..1) */
#define OFF_PIT_LIMITER 396  /* int32 pitLimiterOn */
#define OFF_ABS         400  /* float abs (intervention 0..1) */

#define DL_SHIFT 0x0001u
#define DL_TC    0x0010u
#define DL_ABS   0x0400u

static float read_f32(const uint8_t *base, size_t off) {
    float v = 0.0f;
    memcpy(&v, base + off, sizeof(v));
    return v;
}

static int32_t read_i32(const uint8_t *base, size_t off) {
    int32_t v = 0;
    memcpy(&v, base + off, sizeof(v));
    return v;
}

int WINAPI WinMain(HINSTANCE hInst, HINSTANCE hPrev, LPSTR lpCmdLine, int nCmdShow) {
    (void)hInst; (void)hPrev; (void)nCmdShow;

    int port = 4444;
    if (lpCmdLine && lpCmdLine[0] >= '1' && lpCmdLine[0] <= '9') {
        int p = 0;
        for (const char *s = lpCmdLine; *s >= '0' && *s <= '9'; ++s) {
            p = p * 10 + (*s - '0');
        }
        if (p > 0 && p < 65536) port = p;
    }

    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) return 1;

    SOCKET sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (sock == INVALID_SOCKET) {
        WSACleanup();
        return 1;
    }

    struct sockaddr_in dst;
    memset(&dst, 0, sizeof(dst));
    dst.sin_family = AF_INET;
    dst.sin_port = htons((uint16_t)port);
    dst.sin_addr.s_addr = htonl(INADDR_LOOPBACK);

    HANDLE hMap = NULL;
    const uint8_t *view = NULL;
    char car_tag[4] = {'A', 'C', ' ', ' '};
    int idle_ticks = 0;
    int32_t last_pkt = -1;
    int logged_connect = 0;
    int logged_samples = 0;

    /* Write a tiny startup marker inside C:\ so we can verify bridge ran inside Proton */
    {
        HANDLE hf = CreateFileA("C:\\ac_shm_bridge.log", GENERIC_WRITE, FILE_SHARE_READ,
                                NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
        if (hf != INVALID_HANDLE_VALUE) {
            const char *msg = "ac_shm_bridge started\r\n";
            DWORD wr = 0;
            WriteFile(hf, msg, (DWORD)strlen(msg), &wr, NULL);
            CloseHandle(hf);
        }
    }

    for (;;) {
        if (!view) {
            const char *names[4] = {
                "Local\\acevo_pmf_physics",
                "acevo_pmf_physics",
                "Local\\acpmf_physics",
                "acpmf_physics"
            };
            for (int i = 0; i < 4 && !hMap; ++i) {
                hMap = OpenFileMappingA(FILE_MAP_READ, FALSE, names[i]);
                if (hMap) {
                    memcpy(car_tag, (i < 2) ? "ACEV" : "ACRL", 4);
                }
            }
            if (hMap) {
                view = (const uint8_t *)MapViewOfFile(hMap, FILE_MAP_READ, 0, 0, 0);
                if (!view) {
                    CloseHandle(hMap);
                    hMap = NULL;
                } else {
                    idle_ticks = 0;
                    last_pkt = -1;
                    if (!logged_connect) {
                        logged_connect = 1;
                        HANDLE hf = CreateFileA("C:\\ac_shm_bridge.log", FILE_APPEND_DATA, FILE_SHARE_READ,
                                                NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
                        if (hf != INVALID_HANDLE_VALUE) {
                            const char *msg = (car_tag[2] == 'E') ? "connected: ACEV\r\n" : "connected: ACRL\r\n";
                            DWORD wr = 0;
                            WriteFile(hf, msg, (DWORD)strlen(msg), &wr, NULL);
                            CloseHandle(hf);
                        }
                    }
                }
            }
        }

        if (view) {
            AcPhysicsHeader hdr;
            memcpy(&hdr, view, sizeof(hdr));
            if (hdr.packetId != last_pkt || hdr.rpms > 0) {
                last_pkt = hdr.packetId;
                idle_ticks = 0;

                OutGaugePacket og;
                memset(&og, 0, sizeof(og));
                og.time_ms = GetTickCount();
                memcpy(og.car, car_tag, 4);
                og.gear = (uint8_t)((hdr.gear >= 0 && hdr.gear <= 15) ? hdr.gear : 1);
                og.speed_ms = (hdr.speedKmh > 0.0f) ? (hdr.speedKmh / 3.6f) : 0.0f;
                og.rpm = (hdr.rpms > 0) ? (float)hdr.rpms : 0.0f;
                og.throttle = hdr.gas;
                og.brake = hdr.brake;
                og.fuel = hdr.fuel;

                float tc = read_f32(view, OFF_TC);
                float ab = read_f32(view, OFF_ABS);
                int32_t pit = read_i32(view, OFF_PIT_LIMITER);
                if (tc > 0.05f) og.showLights |= DL_TC;
                if (ab > 0.05f) og.showLights |= DL_ABS;
                if (pit > 0)    og.showLights |= DL_SHIFT;

                sendto(sock, (const char *)&og, sizeof(og), 0,
                       (const struct sockaddr *)&dst, sizeof(dst));

                if (logged_samples < 5 && (hdr.rpms > 0 || hdr.speedKmh > 0.1f || logged_samples == 0)) {
                    logged_samples++;
                    HANDLE hf = CreateFileA("C:\\ac_shm_bridge.log", FILE_APPEND_DATA, FILE_SHARE_READ,
                                            NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
                    if (hf != INVALID_HANDLE_VALUE) {
                        char buf[160];
                        int n = snprintf(buf, sizeof(buf),
                                         "sample pkt=%d gear=%d rpm=%d kmh=%.1f gas=%.2f\r\n",
                                         hdr.packetId, hdr.gear, hdr.rpms, hdr.speedKmh, hdr.gas);
                        DWORD wr = 0;
                        if (n > 0) WriteFile(hf, buf, (DWORD)n, &wr, NULL);
                        CloseHandle(hf);
                    }
                }
            } else {
                idle_ticks++;
                if (idle_ticks > 300) {
                    /* Remap in case session restarted */
                    UnmapViewOfFile(view);
                    CloseHandle(hMap);
                    view = NULL;
                    hMap = NULL;
                }
            }
            Sleep(16); /* ~60 Hz */
        } else {
            /* Stay alive waiting in menus until track loads; Proton terminates us when game exits */
            Sleep(250);
        }
    }

    if (view) UnmapViewOfFile(view);
    if (hMap) CloseHandle(hMap);
    closesocket(sock);
    WSACleanup();
    return 0;
}
