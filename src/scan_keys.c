/**
 * WeChat Key Scanner - Mach API memory scanner
 * Searches for SQLCipher key pattern: x'<96 hex chars>'
 * Requires macOS with DevToolsSecurity enabled
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#define MAX_KEYS 64
#define KEY_HEX_LEN 96

static char found_keys[MAX_KEYS][KEY_HEX_LEN + 1];
static int num_keys = 0;
static int dump_keys = 0;

static int is_duplicate(const char *key) {
    for (int i = 0; i < num_keys; i++) {
        if (strcmp(found_keys[i], key) == 0) return 1;
    }
    return 0;
}

static int is_hex(char c) {
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
}

/**
 * Scan buffer for x'<96 hex chars>' pattern
 */
static void scan_buffer(const unsigned char *buf, size_t len, mach_vm_address_t base_addr) {
    if (len < KEY_HEX_LEN + 3) return;

    for (size_t i = 0; i + KEY_HEX_LEN + 3 <= len; i++) {
        if (buf[i] != 'x' || buf[i + 1] != '\'') continue;

        int valid = 1;
        for (int j = 0; j < KEY_HEX_LEN; j++) {
            if (!is_hex(buf[i + 2 + j])) {
                valid = 0;
                i += j + 1;
                break;
            }
        }
        if (!valid) continue;

        if (buf[i + 2 + KEY_HEX_LEN] != '\'') continue;

        char key[KEY_HEX_LEN + 1];
        memcpy(key, buf + i + 2, KEY_HEX_LEN);
        key[KEY_HEX_LEN] = '\0';

        if (!is_duplicate(key) && num_keys < MAX_KEYS) {
            strcpy(found_keys[num_keys], key);
            num_keys++;
            printf("[+] Candidate key @ 0x%llx\n", base_addr + i);
        }
    }
}

int main(int argc, char *argv[]) {
    int pid_arg_index = 1;
    if (argc == 3 && strcmp(argv[1], "--dump-keys") == 0) {
        dump_keys = 1;
        pid_arg_index = 2;
    }

    if (argc != 2 && argc != 3) {
        fprintf(stderr, "Usage: %s [--dump-keys] <WeChat PID>\n", argv[0]);
        return 1;
    }

    pid_t pid = atoi(argv[pid_arg_index]);
    if (pid <= 0) {
        fprintf(stderr, "[!] Invalid PID: %s\n", argv[pid_arg_index]);
        return 1;
    }

    printf("=== WeChat Key Scanner ===\n");
    printf("[*] Target PID: %d\n", pid);

    // Get task port
    mach_port_t task;
    kern_return_t kr = task_for_pid(mach_task_self(), pid, &task);
    if (kr != KERN_SUCCESS) {
        fprintf(stderr, "[!] task_for_pid failed: %s (code %d)\n",
                mach_error_string(kr), kr);
        fprintf(stderr, "[!] Run with sudo, or ensure DevToolsSecurity is enabled\n");
        return 1;
    }
    printf("[+] Got task port\n");

    // Iterate memory regions
    mach_vm_address_t addr = 0;
    mach_vm_size_t size = 0;
    natural_t depth = 1;
    int regions_scanned = 0;
    size_t total_bytes = 0;

    while (1) {
        struct vm_region_submap_info_64 info;
        mach_msg_type_number_t count = VM_REGION_SUBMAP_INFO_COUNT_64;

        kr = mach_vm_region_recurse(task, &addr, &size, &depth,
                                     (vm_region_recurse_info_t)&info, &count);
        if (kr != KERN_SUCCESS) break;

        if (info.is_submap) {
            depth++;
            continue;
        }

        int readable = (info.protection & VM_PROT_READ);
        int writable = (info.protection & VM_PROT_WRITE);

        if (readable && writable && size >= 16 && size <= 100 * 1024 * 1024) {
            mach_vm_address_t chunk_addr = addr;
            mach_vm_size_t remaining = size;
            size_t chunk_size = 4 * 1024 * 1024;

            while (remaining > 0) {
                mach_vm_size_t to_read = remaining < chunk_size ? remaining : chunk_size;
                vm_offset_t data = 0;
                mach_msg_type_number_t data_cnt = 0;

                kr = mach_vm_read(task, chunk_addr, to_read, &data, &data_cnt);
                if (kr == KERN_SUCCESS && data_cnt > 0) {
                    scan_buffer((unsigned char *)data, data_cnt, chunk_addr);
                    total_bytes += data_cnt;
                    mach_vm_deallocate(mach_task_self(), data, data_cnt);
                }

                chunk_addr += to_read;
                remaining -= to_read;
            }
            regions_scanned++;
        }

        addr += size;
        depth = 1;
    }

    printf("\n[*] Scan complete: %d regions, %.1f MB\n",
           regions_scanned, total_bytes / (1024.0 * 1024.0));
    printf("[*] Found %d candidate keys\n\n", num_keys);

    if (num_keys > 0) {
        if (dump_keys) {
            for (int i = 0; i < num_keys; i++) {
                printf("KEY:%s\n", found_keys[i]);
            }
        }
    } else {
        printf("[!] No keys found. Possible reasons:\n");
        printf("    - WeChat not fully logged in\n");
        printf("    - Open a chat window to trigger key loading\n");
    }

    return 0;
}
