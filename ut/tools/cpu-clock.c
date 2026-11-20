/* Measure the real clock of each core: 8 dependent adds per loop iteration (1 cycle each on
 * A53/A73). The phone has no PMU node, so perf cycle counters are not available.
 * gcc -O1 -o hz cpu-clock.c */
#define _GNU_SOURCE
#include <sched.h>
#include <stdio.h>
#include <time.h>
static double now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9;}
int main(void){
  for(int cpu=0;cpu<8;cpu++){
    cpu_set_t s;CPU_ZERO(&s);CPU_SET(cpu,&s);sched_setaffinity(0,sizeof s,&s);
    unsigned long n=200000000UL, x=0;
    double t=now();
    /* 8 dependent adds per iteration: 1-cycle latency each on A53/A73 */
    for(unsigned long i=0;i<n;i++){
      __asm__ volatile("add %0,%0,#1\n add %0,%0,#1\n add %0,%0,#1\n add %0,%0,#1\n"
                       "add %0,%0,#1\n add %0,%0,#1\n add %0,%0,#1\n add %0,%0,#1\n":"+r"(x));
    }
    t=now()-t;
    printf("cpu%d ~%.0f MHz\n",cpu,n*8/t/1e6);
  }
  return 0;
}
