// SPDX-License-Identifier: MIT
// Both implementations must satisfy the same ordered channel oracle except
// for the two precise cache=0 regions measured in the Task 1 support grid.
#include "VBudgetDiff.h"
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstdint>

static unsigned seed, txn, cycle;
static VBudgetDiff *bus;
static uint32_t rng;
static uint32_t nextWord() {
    rng ^= rng << 13;
    rng ^= rng >> 17;
    rng ^= rng << 5;
    return rng;
}
static void check(bool ok, const char *what) {
    if (ok) return;
    auto &m = *bus;
    fprintf(stderr, "seed=%u txn=%u cycle=%u ref=%u write=%u cache=%u len=%u limit=%u: %s\n",
            seed,txn,cycle,m.use_ref,m.wr,m.cache,m.len,m.lim,what);
    std::exit(1);
}
static void rise() {
    bus->clock = 1;
    bus->eval();
    bus->clock = 0;
    ++cycle;
}
struct Counts {
    unsigned ax=0, w=0, r=0, b=0, bytes=0, debited=0, blocked=0;
};
// A slave accepts addresses and W independently, queues accepted fragments
// and returns ordered data or B. A source holds VALID until handshake.
static void replay(bool ref, uint32_t word, Counts &stats) {
    auto &m=*bus;
    m.use_ref=ref;
    const int n=m.len+1, cap=m.lim+1;
    const bool reject=ref && !m.cache && n<cap;
    const int stride=(!ref && !m.cache) ? n : cap;
    const int nf=reject ? 0 : (n+stride-1)/stride;
    int ax=0, sent=0, w=0, r=0, b=0, got=0;
    bool accepted=false, complete=false, rv=false, bv=false;
    auto last=[&](int k) {return k==n || k%stride==0;};
    auto strb=[&](int k) {return (word+7*k)&15u;};
    for (int t=0;t<4096;++t) {
        const uint32_t bits=nextWord();
        m.av=!accepted;
        m.wv=m.wr && sent<n;
        m.wd=word+sent; m.ws=strb(sent); m.wl=(sent+1==n);
        m.dar=(bits&3)!=0; m.dwr=(bits&12)!=0;
        m.rr=(bits&48)!=0; m.br=(bits&192)!=0;
        rv |= !m.wr && r<std::min(n,ax*stride) && (bits&768)!=0;
        bv |= m.wr && b<ax && w>=std::min(n,(b+1)*stride) && (bits&3072)!=0;
        m.drvalid=rv; m.drdata=word+r; m.drlast=last(r+1);
        m.dbvalid=bv;
        m.eval();
        if (m.av && m.a_ready) accepted=true;
        if (m.wv && m.w_ready) ++sent;
        if (m.dv && m.dar) {
            const int len=std::min(stride,n-ax*stride)-1;
            check(ax<nf && m.da==m.addr+4*ax*stride && m.dl==len,"Ax payload/order");
            ++ax; ++stats.ax;
            stats.bytes+=4*(len+1);
            if (m.debit) stats.debited+=4*(len+1);
        }
        if (m.blocked) ++stats.blocked;
        if (m.dwv && m.dwr) {
            check(!reject && w<sent && m.dwd==word+w && m.dws==strb(w)
                  && m.dwl==last(w+1),"W payload/order");
            ++w; ++stats.w;
        }
        if (rv && m.drr) {rv=false; ++r; ++stats.r;}
        if (bv && m.dbr) {bv=false; ++b; ++stats.b;}
        if (m.rv && m.rr) {
            check(got<n && m.rb==(reject?2:0) && m.rl==(got+1==n) &&
                  (reject ? m.rd==0xbadcab1eu : (got<r && m.rd==word+got)), "R payload/order");
            complete=(++got==n);
        }
        if (m.bv && m.br) {
            check(m.bb==(reject?2:0) && b==nf && sent==n,"B response/order");
            complete=true;
        }
        rise();
        if (complete) {
            check(accepted && ax==nf && (m.wr ? w==(reject?0:n) : r==(reject?0:n)),
                  "transaction counts");
            m.av=m.wv=m.drvalid=m.dbvalid=0;
            m.dar=m.dwr=m.rr=m.br=1;
            m.eval();
            check(!m.dv && !m.dwv && !m.bv && !m.rv,"extra output");
            rise();
            return;
        }
    }
    check(false,"timeout");
}
int main(int argc,char **argv) {
    Verilated::commandArgs(argc,argv);
    VBudgetDiff m;
    bus=&m;
    seed=argc>1 ? std::atoi(argv[1]) : 1;
    const unsigned total=argc>2 ? std::atoi(argv[2]) : 100000;
    rng=0x4d202600u+seed;
    m.clock=0; m.reset=1; m.eval(); rise(); m.eval(); rise(); m.reset=0;
    Counts gold,dut;
    unsigned split=0, errors=0, cells=0;
    std::array<unsigned,1024> seen{};
    for (txn=0;txn<total;++txn) {
        const unsigned cell=txn<1024 ? (txn*733+seed*97)%1024 : nextWord()%1024;
        if (seen[cell]++ == 0) ++cells;
        m.wr=cell&1; m.cache=(cell&2); m.len=(cell>>2)&15; m.lim=cell>>6;
        m.addr=0x80000000u+4*(nextWord()%(1024-m.len));
        const uint32_t word=nextWord();
        split+=!m.cache && m.len>m.lim;
        errors+=!m.cache && m.len<m.lim;
        replay(true,word,gold);
        replay(false,word,dut);
    }
    check(cells==1024 && dut.blocked && dut.debited<=dut.bytes,"coverage");
    printf("%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u\n",
           seed,total,cells,cycle-2,split,errors,gold.ax,gold.w,gold.r,gold.b,
           dut.ax,dut.w,dut.r,dut.b,dut.bytes,dut.debited,dut.blocked);
    if (argc>3) {
        FILE *out=std::fopen(argv[3],"a");
        check(out!=nullptr,"coverage file");
        for (unsigned k=0;k<1024;k++)
            std::fprintf(out,"%u,%c,%u,%u,%u,%u\n",seed,(k&1)?'W':'R',k&2,(k>>2)&15,k>>6,seen[k]);
        check(std::fclose(out)==0,"coverage write");
    }
    m.final();
}
