#include <stdint.h>

__attribute__((noinline, noreturn, naked))
void ProbeHalt(int status __attribute__((unused)))
{
    __asm__ volatile ("bkpt 0");
}

__attribute__((noinline, noreturn, cold))
static void GccInvalidLength(void)
{
    ProbeHalt(201);
}

uint32_t GccBoundedLength(const uint8_t *source, int32_t high)
{
    uint32_t length = 0;

    if (high < 0)
        GccInvalidLength();

    do {
        if (source[length] == 0)
            return length;
        ++length;
    } while (--high >= 0);

    GccInvalidLength();
}
