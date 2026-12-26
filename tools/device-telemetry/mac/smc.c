/*
 * smc.c - minimal AppleSMC reader for Intel Macs (no root, no dependencies).
 *
 * AppleSMC reads do not require elevated privileges, which is why this exists:
 * `powermetrics` needs root and the laptops/servers here have no passwordless sudo.
 *
 * Build: clang -O2 -Wno-deprecated-declarations -framework IOKit -framework CoreFoundation -o smc smc.c
 * Use:   ./smc TC0P TG0D F0Ac
 *
 * Decoded types: sp78 (temperature, /256) and fpe2 (fan RPM, /4).
 * A key that is absent on this model reports type 0 and is skipped by the caller.
 */
#include <stdio.h>
#include <string.h>
#include <IOKit/IOKitLib.h>

#define KERNEL_INDEX_SMC 2
#define SMC_CMD_READ_KEYINFO 9
#define SMC_CMD_READ_BYTES 5

typedef struct { UInt8 major, minor, build, reserved; UInt16 release; } vers_t;
typedef struct { UInt16 version, length; UInt32 cpuPLimit, gpuPLimit, memPLimit; } pLimit_t;
typedef struct { UInt32 dataSize; UInt32 dataType; UInt8 dataAttributes; } keyInfo_t;
typedef char bytes_t[32];

typedef struct {
  UInt32 key;
  vers_t vers;
  pLimit_t pLimit;
  keyInfo_t keyInfo;
  UInt8 result, status, data8;
  UInt32 data32;
  bytes_t bytes;
} keyData_t;

static io_connect_t conn;

static int open_smc(void) {
  io_service_t d = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("AppleSMC"));
  if (!d) return 0;
  kern_return_t r = IOServiceOpen(d, mach_task_self(), 0, &conn);
  IOObjectRelease(d);
  return r == kIOReturnSuccess;
}

static int read_key(const char *s, keyData_t *in, keyData_t *out, UInt32 *type) {
  UInt32 k = 0;
  for (int i = 0; i < 4; i++) k = (k << 8) | (unsigned char)s[i];
  size_t osz = sizeof(keyData_t);
  memset(in, 0, sizeof(*in));
  in->key = k;
  in->data8 = SMC_CMD_READ_KEYINFO;
  if (IOConnectCallStructMethod(conn, KERNEL_INDEX_SMC, in, sizeof(keyData_t), out, &osz) != kIOReturnSuccess) return 0;
  *type = out->keyInfo.dataType;
  /* The second call overwrites `out`, so capture the type first. */
  in->keyInfo = out->keyInfo;
  in->data8 = SMC_CMD_READ_BYTES;
  osz = sizeof(keyData_t);
  if (IOConnectCallStructMethod(conn, KERNEL_INDEX_SMC, in, sizeof(keyData_t), out, &osz) != kIOReturnSuccess) return 0;
  return 1;
}

int main(int argc, char **argv) {
  if (!open_smc()) { printf("SMC_OPEN_FAILED\n"); return 2; }
  for (int i = 1; i < argc; i++) {
    keyData_t in, out;
    UInt32 t = 0;
    if (strlen(argv[i]) != 4) continue;
    if (!read_key(argv[i], &in, &out, &t)) { printf("%s=ERR\n", argv[i]); continue; }
    unsigned b0 = (unsigned char)out.bytes[0], b1 = (unsigned char)out.bytes[1];
    if (t == 0x73703738) {            /* sp78 */
      printf("%s=%.2f\n", argv[i], ((short)((b0 << 8) | b1)) / 256.0);
    } else if (t == 0x66706532) {     /* fpe2 */
      printf("%s=%.2f\n", argv[i], ((b0 << 8) | b1) / 4.0);
    } else {
      printf("%s=type[%08x]\n", argv[i], t);
    }
  }
  return 0;
}
