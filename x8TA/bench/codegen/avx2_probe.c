/* Clang's CPU dispatcher checks AVX2 plus OS XSAVE/YMM availability. */
int main(void) {
    __builtin_cpu_init();
    return __builtin_cpu_supports("avx2") ? 0 : 1;
}
