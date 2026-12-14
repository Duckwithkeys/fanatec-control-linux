/*
 * ac_shm_bridge.c — Tiny Windows/Proton bridge that reads Assetto Corsa
 * (Local\acpmf_*), Assetto Corsa EVO (Local\acevo_pmf_*), and Assetto Corsa
 * Rally (Local\acpmf_*) shared memory and forwards 96-byte OutGauge UDP
 * packets to 127.0.0.1:4444.
 *
 * For Assetto Corsa (AC1, arg "ac1"), also reads:
 *   - acpmf_static   -> exact per-car maxRpm (packed into og.engTemp)
 *   - acpmf_graphics -> live status (only sends when AC_LIVE) & track flag
 *   - acpmf_physics  -> RPM, gear, speed, TC, ABS, Pit Limiter, DRS available/enabled,
 *                       and front-left / front-right wheel lockup under braking.
 *
 * Compile:
 *   x86_64-w64-mingw32-gcc -Wall -Wextra -O2 -s -mwindows ac_shm_bridge.c -o ac_shm_bridge.exe -lws2_32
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
    float    engTemp;     /* For AC1: exact per-car maxRpm from acpmf_static */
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

/* AC1 SPageFilePhysics offsets (Kunos SharedFileOut.h, pack(4)) */
#define AC1_OFF_WHEEL_SLIP_FL  56
#define AC1_OFF_WHEEL_SLIP_FR  60
#define AC1_OFF_DRS            200
#define AC1_OFF_TC             204
#define AC1_OFF_PIT_LIMITER    248
#define AC1_OFF_ABS            252
#define AC1_OFF_DRS_AVAIL      340
#define AC1_OFF_DRS_ENABLED    344

/* AC1 SPageFileGraphic & SPageFileStatic offsets */
#define AC1_GFX_OFF_STATUS     4    /* 0=OFF, 1=REPLAY, 2=LIVE, 3=PAUSE */
#define AC1_GFX_OFF_FLAG       268  /* 0=NONE,1=BLUE,2=YELLOW,3=BLACK,4=WHITE,5=CHECKERED,6=PENALTY */
#define AC1_STATIC_OFF_MAXRPM  412  /* int32 maxRpm */

/* Offsets in SPageFilePhysics for AC EVO & AC Rally */
#define EVO_OFF_TC             368
#define EVO_OFF_PIT_LIMITER    396
#define EVO_OFF_ABS            400

/* OutGauge showLights bitmasks */
#define DL_SHIFT 0x0001u
#define DL_TC    0x0010u
#define DL_ABS   0x0400u

/* Extended F1 flags packed into OutGaugePacket.flags */
#define F1_FLAG_MASK       0x000Fu
#define F1_PIT_LIMITER     0x0010u
#define F1_DRS_AVAILABLE   0x0020u
#define F1_DRS_ENABLED     0x0040u
#define F1_LOCKUP_FL       0x0080u
#define F1_LOCKUP_FR       0x0100u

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

static HANDLE open_shm_pair(const char *a, const char *b) {
    HANDLE h = OpenFileMappingA(FILE_MAP_READ, FALSE, a);
    if (!h && b) h = OpenFileMappingA(FILE_MAP_READ, FALSE, b);
    return h;
}

int WINAPI WinMain(HINSTANCE hInst, HINSTANCE hPrev, LPSTR lpCmdLine, int nCmdShow) {
    (void)hInst; (void)hPrev; (void)nCmdShow;

    /* Prevent duplicate bridge instances in the same Wine/Proton prefix */
    HANDLE hMutex = CreateMutexA(NULL, TRUE, "Local\\FanatecAcShmBridgeMutex");
    if (hMutex && GetLastError() == ERROR_ALREADY_EXISTS) {
        CloseHandle(hMutex);
        return 0;
    }

    int port = 4444;
    int force_ac1 = 0;
    if (lpCmdLine) {
        if (lpCmdLine[0] >= '1' && lpCmdLine[0] <= '9') {
            int p = 0;
            for (const char *s = lpCmdLine; *s >= '0' && *s <= '9'; ++s) {
                p = p * 10 + (*s - '0');
            }
            if (p > 0 && p < 65536) port = p;
        }
        if (strstr(lpCmdLine, "ac1") != NULL) {
            force_ac1 = 1;
        }
    }

    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
        if (hMutex) CloseHandle(hMutex);
        return 1;
    }

    SOCKET sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (sock == INVALID_SOCKET) {
        WSACleanup();
        if (hMutex) CloseHandle(hMutex);
        return 1;
    }

    struct sockaddr_in dst;
    memset(&dst, 0, sizeof(dst));
    dst.sin_family = AF_INET;
    dst.sin_port = htons((uint16_t)port);
    dst.sin_addr.s_addr = htonl(INADDR_LOOPBACK);

    HANDLE hMap = NULL;
    const uint8_t *view = NULL;
    HANDLE hGfx = NULL;
    const uint8_t *gfx_view = NULL;
    HANDLE hStatic = NULL;
    const uint8_t *static_view = NULL;

    char car_tag[4] = {'A', 'C', ' ', ' '};
    int is_ac1 = force_ac1;
    int idle_ticks = 0;
    int32_t last_pkt = -1;
    int has_received_live_pkt = 0;
    int logged_connect = 0;
    int logged_samples = 0;

    for (;;) {
        if (!view) {
            const char *names[4] = {
                "Local\\acevo_pmf_physics",
                "acevo_pmf_physics",
                "Local\\acpmf_physics",
                "acpmf_physics"
            };
            int start_i = force_ac1 ? 2 : 0;
            for (int i = start_i; i < 4 && !hMap; ++i) {
                hMap = OpenFileMappingA(FILE_MAP_READ, FALSE, names[i]);
                if (hMap) {
                    if (i < 2) {
                        memcpy(car_tag, "ACEV", 4);
                        is_ac1 = 0;
                    } else if (force_ac1) {
                        memcpy(car_tag, "AC1 ", 4);
                        is_ac1 = 1;
                    } else {
                        memcpy(car_tag, "ACRL", 4);
                        is_ac1 = 0;
                    }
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
                    if (is_ac1) {
                        hGfx = open_shm_pair("Local\\acpmf_graphics", "acpmf_graphics");
                        if (hGfx) gfx_view = (const uint8_t *)MapViewOfFile(hGfx, FILE_MAP_READ, 0, 0, 0);
                        hStatic = open_shm_pair("Local\\acpmf_static", "acpmf_static");
                        if (hStatic) static_view = (const uint8_t *)MapViewOfFile(hStatic, FILE_MAP_READ, 0, 0, 0);
                    }
                    if (!logged_connect) {
                        logged_connect = 1;
                        HANDLE hf = CreateFileA("C:\\ac_shm_bridge.log", GENERIC_WRITE, FILE_SHARE_READ,
                                                NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
                        if (hf != INVALID_HANDLE_VALUE) {
                            char msg[64];
                            int n = snprintf(msg, sizeof(msg), "connected: %.4s (gfx=%d static=%d)\r\n",
                                             car_tag, gfx_view != NULL, static_view != NULL);
                            DWORD wr = 0;
                            if (n > 0) WriteFile(hf, msg, (DWORD)n, &wr, NULL);
                            CloseHandle(hf);
                        }
                    }
                }
            }
        }

        if (view) {
            AcPhysicsHeader hdr;
            memcpy(&hdr, view, sizeof(hdr));

            /* Only emit telemetry when packetId actively advances (never send frozen/stale SHM) */
            int is_advancing = (hdr.packetId != last_pkt && last_pkt != -1);
            if (last_pkt == -1) {
                last_pkt = hdr.packetId;
            }

            if (is_advancing) {
                last_pkt = hdr.packetId;
                idle_ticks = 0;
                has_received_live_pkt = 1;

                /* In AC1, skip sending LEDs when paused/menu/off (status != 2 AC_LIVE) */
                int ac1_live = 1;
                if (is_ac1) {
                    if (!gfx_view) {
                        if (!hGfx) hGfx = open_shm_pair("Local\\acpmf_graphics", "acpmf_graphics");
                        if (hGfx) gfx_view = (const uint8_t *)MapViewOfFile(hGfx, FILE_MAP_READ, 0, 0, 0);
                    }
                    if (!static_view) {
                        if (!hStatic) hStatic = open_shm_pair("Local\\acpmf_static", "acpmf_static");
                        if (hStatic) static_view = (const uint8_t *)MapViewOfFile(hStatic, FILE_MAP_READ, 0, 0, 0);
                    }
                    if (gfx_view) {
                        int32_t status = read_i32(gfx_view, AC1_GFX_OFF_STATUS);
                        if (status != 2) ac1_live = 0;
                    }
                }

                if (ac1_live) {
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

                    if (is_ac1) {
                        int32_t max_rpm = 0;
                        if (static_view) {
                            max_rpm = read_i32(static_view, AC1_STATIC_OFF_MAXRPM);
                            if (max_rpm >= 3000 && max_rpm <= 25000) {
                                og.engTemp = (float)max_rpm;
                            }
                        }

                        float tc = read_f32(view, AC1_OFF_TC);
                        float ab = read_f32(view, AC1_OFF_ABS);
                        int32_t pit = read_i32(view, AC1_OFF_PIT_LIMITER);
                        float drs_f = read_f32(view, AC1_OFF_DRS);
                        int32_t drs_avail = read_i32(view, AC1_OFF_DRS_AVAIL);
                        int32_t drs_en = read_i32(view, AC1_OFF_DRS_ENABLED);
                        float slip_fl = read_f32(view, AC1_OFF_WHEEL_SLIP_FL);
                        float slip_fr = read_f32(view, AC1_OFF_WHEEL_SLIP_FR);

                        if (tc > 0.02f) og.showLights |= DL_TC;
                        if (ab > 0.02f) og.showLights |= DL_ABS;
                        if (max_rpm >= 3000 && hdr.rpms >= (int32_t)(max_rpm * 0.965f)) {
                            og.showLights |= DL_SHIFT;
                        }

                        uint16_t f1_flags = 0;
                        if (gfx_view) {
                            int32_t flag = read_i32(gfx_view, AC1_GFX_OFF_FLAG);
                            if (flag > 0 && flag <= 6) {
                                f1_flags |= (uint16_t)(flag & F1_FLAG_MASK);
                            }
                        }
                        if (pit > 0) f1_flags |= F1_PIT_LIMITER;
                        if (drs_avail > 0 && hdr.speedKmh > 40.0f) f1_flags |= F1_DRS_AVAILABLE;
                        if (drs_en > 0 || drs_f > 0.5f) f1_flags |= F1_DRS_ENABLED;
                        if (hdr.brake > 0.25f && hdr.speedKmh > 25.0f) {
                            if (slip_fl > 2.2f) f1_flags |= F1_LOCKUP_FL;
                            if (slip_fr > 2.2f) f1_flags |= F1_LOCKUP_FR;
                        }
                        og.flags = f1_flags;
                    } else {
                        float tc = read_f32(view, EVO_OFF_TC);
                        float ab = read_f32(view, EVO_OFF_ABS);
                        int32_t pit = read_i32(view, EVO_OFF_PIT_LIMITER);
                        if (tc > 0.05f) og.showLights |= DL_TC;
                        if (ab > 0.05f) og.showLights |= DL_ABS;
                        if (pit > 0)    og.showLights |= DL_SHIFT;
                    }

                    sendto(sock, (const char *)&og, sizeof(og), 0,
                           (const struct sockaddr *)&dst, sizeof(dst));

                    if (logged_samples < 5 && (hdr.rpms > 0 || hdr.speedKmh > 0.1f)) {
                        logged_samples++;
                        HANDLE hf = CreateFileA("C:\\ac_shm_bridge.log", FILE_APPEND_DATA, FILE_SHARE_READ,
                                                NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
                        if (hf != INVALID_HANDLE_VALUE) {
                            char buf[192];
                            int n = snprintf(buf, sizeof(buf),
                                             "sample pkt=%d gear=%d rpm=%d maxRpm=%.0f kmh=%.1f flags=0x%04x\r\n",
                                             hdr.packetId, hdr.gear, hdr.rpms, og.engTemp, hdr.speedKmh, og.flags);
                            DWORD wr = 0;
                            if (n > 0) WriteFile(hf, buf, (DWORD)n, &wr, NULL);
                            CloseHandle(hf);
                        }
                    }
                }
            } else {
                idle_ticks++;
                /* After ~3 seconds with no advancing packets, release SHM handles; if AC1 session ended, exit cleanly */
                if (idle_ticks > 180) {
                    UnmapViewOfFile(view);
                    CloseHandle(hMap);
                    view = NULL;
                    hMap = NULL;
                    if (gfx_view) { UnmapViewOfFile(gfx_view); gfx_view = NULL; }
                    if (hGfx) { CloseHandle(hGfx); hGfx = NULL; }
                    if (static_view) { UnmapViewOfFile(static_view); static_view = NULL; }
                    if (hStatic) { CloseHandle(hStatic); hStatic = NULL; }
                    if (force_ac1 && has_received_live_pkt) {
                        /* Race session ended; telemetry.py will re-attach when acs.exe launches again */
                        break;
                    }
                    idle_ticks = 0;
                }
            }
            Sleep(16); /* ~60 Hz */
        } else {
            Sleep(250);
        }
    }

    if (view) UnmapViewOfFile(view);
    if (hMap) CloseHandle(hMap);
    if (gfx_view) UnmapViewOfFile(gfx_view);
    if (hGfx) CloseHandle(hGfx);
    if (static_view) UnmapViewOfFile(static_view);
    if (hStatic) CloseHandle(hStatic);
    closesocket(sock);
    WSACleanup();
    if (hMutex) CloseHandle(hMutex);
    return 0;
}
