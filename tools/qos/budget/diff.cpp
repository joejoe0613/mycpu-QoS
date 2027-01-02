// SPDX-License-Identifier: MIT
// Both implementations must satisfy the same ordered channel oracle except
// for the two precise cache=0 regions measured in the Task 1 support grid.
#include "VBudgetDiff.h"
#include <algorithm>
#include <array>
#include <vector>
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
    fprintf(stderr, "seed=%u txn=%u cycle=%u write=%u cache=%u len=%u limit=%u: %s\n",
            seed,txn,cycle,m.wr,m.cache,m.len,m.lim,what);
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
struct Lane {
    VBudgetDiff &m;
    unsigned i;
    uint32_t word;
    Counts &stats;
    const bool ref=i==0;
    const int n=m.len+1, cap=m.lim+1;
    const bool reject=ref && !m.cache && n<cap;
    const int stride=(!ref && !m.cache) ? n : cap;
    const int nf=reject ? 0 : (n+stride-1)/stride;
    int ax=0, sent=0, w=0, r=0, b=0, got=0;
    bool accepted=false, complete=false, rv=false, bv=false;
    std::vector<uint64_t> addresses, writes, responses;
    bool last(int k) const { return k==n || k%stride==0; }
    unsigned strb(int k) const { return (word+7*k)&15u; }

    void drive() {
        if (complete) {
            m.av[i]=m.wv[i]=m.drvalid[i]=m.dbvalid[i]=0;
            m.dar[i]=m.dwr[i]=m.rr[i]=m.br[i]=1;
            return;
        }
        const uint32_t bits=nextWord();
        m.av[i]=!accepted;
        m.wv[i]=m.wr && sent<n;
        m.wd[i]=word+sent; m.ws[i]=strb(sent); m.wl[i]=(sent+1==n);
        m.dar[i]=(bits&3)!=0; m.dwr[i]=(bits&12)!=0;
        m.rr[i]=(bits&48)!=0; m.br[i]=(bits&192)!=0;
        rv |= !m.wr && r<std::min(n,ax*stride) && (bits&768)!=0;
        bv |= m.wr && b<ax && w>=std::min(n,(b+1)*stride) && (bits&3072)!=0;
        m.drvalid[i]=rv; m.drdata[i]=word+r; m.drlast[i]=last(r+1);
        m.dbvalid[i]=bv;
    }
    void sample() {
        if (complete) {
            check(!m.dv[i] && !m.dwv[i] && !m.bv[i] && !m.rv[i],"extra output");
            return;
        }
        if (m.av[i] && m.a_ready[i]) accepted=true;
        if (m.wv[i] && m.w_ready[i]) ++sent;
        if (m.dv[i] && m.dar[i]) {
            const int len=std::min(stride,n-ax*stride)-1;
            check(ax<nf && m.da[i]==m.addr+4*ax*stride && m.dl[i]==len,"Ax payload/order");
            addresses.push_back((uint64_t(m.da[i])<<8)|m.dl[i]);
            ++ax; ++stats.ax;
            stats.bytes+=4*(len+1);
            if (m.debit[i]) stats.debited+=4*(len+1);
        }
        if (m.blocked[i]) ++stats.blocked;
        if (m.dwv[i] && m.dwr[i]) {
            check(!reject && w<sent && m.dwd[i]==word+w && m.dws[i]==strb(w)
                  && m.dwl[i]==last(w+1),"W payload/order");
            writes.push_back((uint64_t(m.dwd[i])<<5)|(m.dws[i]<<1)|
                             ((m.cache || m.len==m.lim) && m.dwl[i]));
            ++w; ++stats.w;
        }
        if (rv && m.drr[i]) {rv=false; ++r; ++stats.r;}
        if (bv && m.dbr[i]) {bv=false; ++b; ++stats.b;}
        if (m.rv[i] && m.rr[i]) {
            check(got<n && m.rb[i]==(reject?2:0) && m.rl[i]==(got+1==n) &&
                  (reject ? m.rd[i]==0xbadcab1eu : (got<r && m.rd[i]==word+got)), "R payload/order");
            responses.push_back((uint64_t(m.rd[i])<<3)|(m.rb[i]<<1)|m.rl[i]);
            complete=(++got==n);
        }
        if (m.bv[i] && m.br[i]) {
            check(m.bb[i]==(reject?2:0) && b==nf && sent==n,"B response/order");
            responses.push_back(m.bb[i]);
            complete=true;
        }
        if (complete) {
            check(accepted && ax==nf && (m.wr ? w==(reject?0:n) : r==(reject?0:n)),
                  "transaction counts");
        }
    }
};
static void replay(uint32_t word, Counts &gold, Counts &dut) {
    auto &m=*bus;
    Lane ref{m,0,word,gold}, port{m,1,word,dut};
    for (int t=0;t<4096;++t) {
        m.begin_txn=t==0;
        ref.drive();
        port.drive();
        m.eval();
        ref.sample();
        port.sample();
        rise();
        if (ref.complete && port.complete) {
            m.begin_txn=0;
            ref.drive();
            port.drive();
            m.eval();
            ref.sample();
            port.sample();
            rise();
            // Both lanes have already checked every beat against the oracle.
            // A reference split changes fragment addresses and WLAST only.
            if (!ref.reject) {
                check(ref.responses==port.responses,"upstream responses");
                check(ref.writes==port.writes,"downstream W");
                if (m.cache || m.len==m.lim)
                    check(ref.addresses==port.addresses,"downstream Ax");
            }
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
        replay(word,gold,dut);
    }
    check(cells==1024 && dut.blocked && dut.debited<=dut.bytes,"coverage");
    printf("%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u\n",
           seed,total,cells,cycle-2,split,errors,gold.ax,gold.w,gold.r,gold.b,
           dut.ax,dut.w,dut.r,dut.b,dut.bytes,dut.debited,dut.blocked);
    m.final();
}
