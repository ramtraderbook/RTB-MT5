"""Canonical same-spawn tick bytes and correlated START/END verification."""

from __future__ import annotations

import hashlib
import json
import math
import operator
import re
import struct
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rtb.broker_clock import BrokerClock, broker_local_to_utc
from rtb.causal_manifest import CAUSAL_TIMEFRAME_SECONDS, require_valid_causal_manifest
from rtb.dependency_timeframes import has_relative_declarations, parse_dependency_declarations
from rtb.mql_lifecycle import LIFECYCLE_PATTERNS, has_complete_lifecycle
from rtb.tester.journal import JournalAppendReader

if TYPE_CHECKING:
    from rtb.tester.mql_tick_reader import MqlTickCarryForward
    from rtb.tester.receipt import EffectiveRunInputs


_HEADER = b"RTBTICK\0" + struct.pack(">I", 2)
_DOMAIN = "rtb.tester.attestation"
_PREFIX = "RTB_ATTEST|"
_DIAG_PREFIX = "RTB_ATTEST_DIAG|"
_MQL_JOURNAL_PRINT_BUDGET = 4000
_SEGMENT_PREFIX = "RTB_TICK_SEGMENT|"
_SEGMENT_FRAME_SCHEMA = "rtb.tick-segment-frame/v2"
_ATTESTATION_SCHEMA_VERSION = 2
_DIGEST = frozenset("0123456789abcdef")
# MT5 server data can carry opaque service bit 0x400. Its semantic is undocumented and
# Model4 can omit it while CopyTicksRange reports identical price-bearing data. Validate
# the raw flags fail-closed, but deliberately exclude all flags from attested identity.
_ALLOWED_TICK_FLAG_MASK = 0x4FE
_TICK_SOURCE_FIELDS = (
    "time", "time_msc", "bid", "ask", "last", "volume", "volume_real", "flags"
)
_CANONICAL_TICK_SCHEMA = (
    ("time", ">q", ">i8"), ("time_msc", ">q", ">i8"), ("bid", ">d", ">f8"), ("ask", ">d", ">f8"),
    ("last", ">d", ">f8"), ("volume", ">Q", ">u8"), ("volume_real", ">d", ">f8"),
)
CANONICAL_TICK_FIELDS = tuple(name for name, _struct, _numpy in _CANONICAL_TICK_SCHEMA)
_MQL_TICK_FLAG_MASK_TOKEN = "/*RTB_ALLOWED_TICK_FLAG_MASK*/"
_MQL_TIMEFRAMES = frozenset(
    f"PERIOD_{value}"
    for value in "M1 M2 M3 M4 M5 M6 M10 M12 M15 M20 M30 H1 H2 H3 H4 H6 H8 H12 D1 W1 MN1".split()
)
KERNEL_INPUT_TYPES: dict[str, str] = {
    "InpMagicNumber": "long",
    "InpMaxPositions": "int",
    "InpRiskPerTrade": "double",
    "InpFixedLot": "double",
    "InpDiagnosticMode": "bool",
}
"""The kernel-reserved inputs every statically checked Expert declares.

The instrumented observer reports them beside the design parameters, so a
dispatch whose authority names them (a linked library reuse configures the
target-owned magic and the pinned kernel values) is attested at runtime. It must
equal `rtb.flow.staticcheck._RESERVED_INPUT_TYPES`; a test pins that agreement.
"""

def _observed_inputs_match(observed: object, authority: object) -> bool:
    """Whether every authorized input was observed with exactly its value.

    The authority is the full map a dispatch configures. Every one of its
    entries must be observed, with an equal value and the same boolean-ness
    (`True == 1` in Python). The observer may additionally report a
    kernel-reserved input the authority does not name -- an authored dispatch
    leaves those at the compiled defaults -- but any other observed key, or any
    authorized key that was not observed, refuses.
    """
    if not isinstance(observed, dict) or not isinstance(authority, dict):
        return False
    for name, value in authority.items():
        if name not in observed:
            return False
        seen = observed[name]
        if isinstance(seen, bool) is not isinstance(value, bool) or seen != value:
            return False
    return all(name in authority or name in KERNEL_INPUT_TYPES for name in observed)


_MT5_PERIOD_CODES = {
    **{f"M{value}": value for value in (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30)},
    **{f"H{value}": 16384 + value for value in (1, 2, 3, 4, 6, 8, 12)},
    "D1": 16408,
    "W1": 32769,
    "MN1": 49153,
}
_CAUSAL_FIXED_SECONDS = {
    "PERIOD_M1": 60,
    "PERIOD_M5": 300,
    "PERIOD_M15": 900,
    "PERIOD_M30": 1800,
    "PERIOD_H1": 3600,
    "PERIOD_H4": 14400,
    "PERIOD_D1": 86400,
}

_MQL_SOURCE_TEMPLATE = r"""#define RTB_ALLOWED_TICK_FLAG_MASK /*RTB_ALLOWED_TICK_FLAG_MASK*/
input string InpAttestationAttemptId = "";
input string InpAttestationReservationSha256 = "";
input long InpAttestationWindowStartMsc = 0;
input long InpAttestationWindowEndMsc = 0;
union RTBDoubleBits { double value; ulong bits; };
uint g_rtb_sha[8];
uchar g_rtb_sha_block[64];
int g_rtb_sha_size=0;
ulong g_rtb_sha_total=0;
ulong g_rtb_count=0;
int g_rtb_daily_count=0; string g_rtb_daily_day[2048];
double g_rtb_daily_bid_min[2048],g_rtb_daily_bid_max[2048];
double g_rtb_daily_ask_min[2048],g_rtb_daily_ask_max[2048];
bool g_rtb_invalid=false;
bool g_rtb_end_attempted=false;
int g_rtb_sha_final_failure=0;
const int RTB_JOURNAL_PRINT_BUDGET=4000;

uint RTBRotateRight(const uint value,const int bits)
  { return (value>>bits)|(value<<(32-bits)); }
void RTBSHA256Transform()
  {
   const uint k[64]={
    0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
    0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
    0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
    0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
    0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
    0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
    0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
    0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
   uint w[64];
   for(int i=0;i<16;i++)
     { int j=i*4; w[i]=((uint)g_rtb_sha_block[j]<<24)|((uint)g_rtb_sha_block[j+1]<<16)|
                       ((uint)g_rtb_sha_block[j+2]<<8)|(uint)g_rtb_sha_block[j+3]; }
   for(int i=16;i<64;i++)
     { uint s0=RTBRotateRight(w[i-15],7)^RTBRotateRight(w[i-15],18)^(w[i-15]>>3);
       uint s1=RTBRotateRight(w[i-2],17)^RTBRotateRight(w[i-2],19)^(w[i-2]>>10);
       w[i]=w[i-16]+s0+w[i-7]+s1; }
   uint a=g_rtb_sha[0],b=g_rtb_sha[1],c=g_rtb_sha[2],d=g_rtb_sha[3];
   uint e=g_rtb_sha[4],f=g_rtb_sha[5],g=g_rtb_sha[6],h=g_rtb_sha[7];
   for(int i=0;i<64;i++)
     { uint s1=RTBRotateRight(e,6)^RTBRotateRight(e,11)^RTBRotateRight(e,25);
       uint ch=(e&f)^((~e)&g); uint temp1=h+s1+ch+k[i]+w[i];
       uint s0=RTBRotateRight(a,2)^RTBRotateRight(a,13)^RTBRotateRight(a,22);
       uint maj=(a&b)^(a&c)^(b&c); uint temp2=s0+maj;
       h=g; g=f; f=e; e=d+temp1; d=c; c=b; b=a; a=temp1+temp2; }
   g_rtb_sha[0]+=a; g_rtb_sha[1]+=b; g_rtb_sha[2]+=c; g_rtb_sha[3]+=d;
   g_rtb_sha[4]+=e; g_rtb_sha[5]+=f; g_rtb_sha[6]+=g; g_rtb_sha[7]+=h;
  }
void RTBPushByte(const uchar value)
  {
   if(g_rtb_sha_total==ULONG_MAX) { g_rtb_invalid=true; return; }
   g_rtb_sha_block[g_rtb_sha_size++]=value; g_rtb_sha_total++;
   if(g_rtb_sha_size==64) { RTBSHA256Transform(); g_rtb_sha_size=0; }
  }
void RTBPushU64(const ulong value)
  { for(int shift=56;shift>=0;shift-=8) RTBPushByte((uchar)(value>>shift)); }
void RTBPushI64(const long value) { RTBPushU64((ulong)value); }
void RTBPushU32(const uint value)
  { for(int shift=24;shift>=0;shift-=8) RTBPushByte((uchar)(value>>shift)); }
void RTBPushDouble(const double value)
  { RTBDoubleBits raw; raw.value=value; RTBPushU64(raw.bits); }
void RTBSHA256Init()
  {
   g_rtb_sha[0]=0x6a09e667; g_rtb_sha[1]=0xbb67ae85;
   g_rtb_sha[2]=0x3c6ef372; g_rtb_sha[3]=0xa54ff53a;
   g_rtb_sha[4]=0x510e527f; g_rtb_sha[5]=0x9b05688c;
   g_rtb_sha[6]=0x1f83d9ab; g_rtb_sha[7]=0x5be0cd19;
   g_rtb_sha_size=0; g_rtb_sha_total=0;
  }
bool RTBSHA256Final(string &hex)
  {
   g_rtb_sha_final_failure=0;
   if(g_rtb_invalid || g_rtb_sha_total>ULONG_MAX/8)
     { g_rtb_sha_final_failure=1; return false; }
   const ulong bit_length=g_rtb_sha_total*8;
   RTBPushByte(0x80);
   while(g_rtb_sha_size!=56) RTBPushByte(0);
   for(int shift=56;shift>=0;shift-=8) RTBPushByte((uchar)(bit_length>>shift));
   if(g_rtb_invalid || g_rtb_sha_size!=0)
     { g_rtb_sha_final_failure=2; return false; }
   hex=""; for(int i=0;i<8;i++) hex+=StringFormat("%08x",g_rtb_sha[i]);
   if(StringLen(hex)!=64) { g_rtb_sha_final_failure=3; return false; }
   return true;
  }

struct RTBState {uint h[8];uchar block[64];int size;ulong total;bool invalid;} ;RTBState g_ssha;
uchar g_sum[8][32];ulong g_scount=0;long g_sfrom=0,g_sto=0,g_wfrom=0,g_wto=0;int g_sindex=0;
string g_snames[7]={"time","time_msc","bid","ask","last","volume","volume_real"} ;
void RTBSave(RTBState &s){ArrayCopy(s.h,g_rtb_sha);ArrayCopy(s.block,g_rtb_sha_block);
s.size=g_rtb_sha_size;s.total=g_rtb_sha_total;s.invalid=g_rtb_invalid;}
void RTBRestore(RTBState &s){ArrayCopy(g_rtb_sha,s.h);ArrayCopy(g_rtb_sha_block,s.block);
g_rtb_sha_size=s.size;g_rtb_sha_total=s.total;g_rtb_invalid=s.invalid;} void RTBMerge(RTBState &s){
bool invalid=g_rtb_invalid;RTBRestore(s);if(invalid)g_rtb_invalid=true;} void RTBText(string value){
uchar bytes[];int n=StringToCharArray(value,bytes,0,WHOLE_ARRAY,CP_UTF8);for(int i=0;i<n-1;
i++)RTBPushByte(bytes[i]);} void RTBPushCanonicalTick(const MqlTick &t){RTBPushByte(1);
RTBPushI64((long)t.time);RTBPushI64(t.time_msc);RTBPushDouble(t.bid);RTBPushDouble(t.ask);
RTBPushDouble(t.last);RTBPushU64(t.volume);RTBPushDouble(t.volume_real);}
int RTBNibble(string c){return StringFind("0123456789abcdef",c);} void RTBAdd(int slot,string hex){
int carry=0;for(int i=31;i>=0;i--){
int b=16*RTBNibble(StringSubstr(hex,i*2,1))+RTBNibble(StringSubstr(hex,i*2+1,1));
int sum=(int)g_sum[slot][i]+b+carry;g_sum[slot][i]=(uchar)(sum&255);carry=sum>>8;} }
void RTBBegin(string domain,RTBState &saved){RTBSave(saved);RTBSHA256Init();RTBText(domain);
RTBPushByte(0);} void RTBEnd(int slot,RTBState &saved){string hex="";bool ok=RTBSHA256Final(hex);
if(ok)RTBAdd(slot,hex);RTBRestore(saved);if(!ok)g_rtb_invalid=true;}
void RTBRecord(const MqlTick &t){RTBState s;RTBBegin("rtb.tick-segment.multiset/v2",s);
RTBPushCanonicalTick(t);RTBEnd(0,s);} void RTBField(int slot,string name,const MqlTick &t){
RTBState s;RTBBegin("rtb.tick-segment.field/"+name+"/v2",s);if(slot==1)RTBPushI64((long)t.time);
else if(slot==2)RTBPushI64(t.time_msc);else if(slot==3)RTBPushDouble(t.bid);
else if(slot==4)RTBPushDouble(t.ask);else if(slot==5)RTBPushDouble(t.last);
else if(slot==6)RTBPushU64(t.volume);else RTBPushDouble(t.volume_real);
RTBEnd(slot,s);} string RTBReduce(string domain,int slot){RTBSHA256Init();
RTBText(domain);RTBPushU64(g_scount);for(int i=0;i<32;i++)RTBPushByte(g_sum[slot][i]);string hex="";
if(!RTBSHA256Final(hex))g_rtb_invalid=true;return hex;} long RTBNext(long value){MqlDateTime p;
if(!TimeToStruct((datetime)(value/1000),p)){g_rtb_invalid=true;return 0;} p.hour=0;p.min=0;p.sec=0;
return MathMin(g_wto,(long)(StructToTime(p)+86400)*1000);} void RTBReset(){RTBState aggregate;
RTBSave(aggregate);g_scount=0;ArrayInitialize(g_sum,0);RTBSHA256Init();
RTBText("rtb.tick-segment.ordered/v2");RTBSave(g_ssha);g_sto=RTBNext(g_sfrom);RTBMerge(aggregate);}
string RTBIdentity(string event){return StringFormat(
"\"schema\":\"rtb.tick-segment-frame/v2\",\"event\":\"%s\","
"\"attempt_id\":\"%s\",\"reservation_sha256\":\"%s\"",
event,InpAttestationAttemptId,InpAttestationReservationSha256);} string RTBFields(){
string value="{";for(int i=0;i<7;i++){if(i>0)value+=",";
value+=StringFormat("\"%s\":[%I64u,\"%s\"]",g_snames[i],g_scount,
RTBReduce("rtb.tick-segment.field/"+g_snames[i]+"/v2",i+1));} return value+"}";}
long RTBSegmentCount(){return (g_wto-1)/86400000-g_wfrom/86400000+1;}
bool RTBSegmentInit(){g_wfrom=InpAttestationWindowStartMsc;g_wto=InpAttestationWindowEndMsc;
if(g_wfrom<0||g_wfrom>=g_wto||RTBSegmentCount()>2048)return false;g_sfrom=g_wfrom;
g_sindex=0;RTBReset();PrintFormat("RTB_TICK_SEGMENT|{%s,\"symbol\":\"%s\",\"period\":%d,"
"\"start_msc\":%I64d,\"end_msc\":%I64d}",RTBIdentity("START"),RTBJson(_Symbol),
(int)_Period,g_wfrom,g_wto);return true;} void RTBSegmentEmit(){RTBState aggregate;
RTBSave(aggregate);RTBRestore(g_ssha);string ordered="";
if(!RTBSHA256Final(ordered))g_rtb_invalid=true;string fields=RTBFields();
PrintFormat("RTB_TICK_SEGMENT|{%s,\"index\":%d,\"start_msc\":%I64d,"
"\"end_msc\":%I64d,\"count\":%I64u,\"ordered_digest\":\"%s\","
"\"multiset_digest\":\"%s\",\"fields\":%s}",RTBIdentity("SEGMENT"),g_sindex,
g_sfrom,g_sto,g_scount,ordered,RTBReduce("rtb.tick-segment.multiset/v2",0),fields);g_sindex++;
g_sfrom=g_sto;RTBMerge(aggregate);if(g_sfrom<g_wto)RTBReset();}
bool RTBSegmentTick(const MqlTick &t){if(t.time_msc<g_sfrom||t.time_msc>=g_wto){g_rtb_invalid=true;
return false;} while(t.time_msc>=g_sto)RTBSegmentEmit();RTBState aggregate;RTBSave(aggregate);
RTBRestore(g_ssha);RTBRecord(t);for(int i=0;i<7;i++)RTBField(i+1,g_snames[i],t);
RTBPushCanonicalTick(t);RTBSave(g_ssha);RTBMerge(aggregate);if(g_scount==ULONG_MAX){
g_rtb_invalid=true;return false;} g_scount++;return true;} bool RTBSegmentFinish(){
while(g_sfrom<g_wto)RTBSegmentEmit();if(g_rtb_invalid)return false;
PrintFormat("RTB_TICK_SEGMENT|{%s,\"segments\":%d}",RTBIdentity("END"),g_sindex);return true;}
string RTBJson(string value)
  {
   StringReplace(value,"\\","\\\\");
   StringReplace(value,"\"","\\\"");
   StringReplace(value,"\r","\\r");
   StringReplace(value,"\n","\\n");
   StringReplace(value,"\t","\\t");
   return value;
  }
string RTBIso(datetime value)
  { MqlDateTime parts; if(!TimeToStruct(value,parts)) { g_rtb_invalid=true; return ""; }
   return StringFormat("%04d-%02d-%02dT%02d:%02d:%02d",parts.year,parts.mon,
                       parts.day,parts.hour,parts.min,parts.sec); }
string RTBSessionJson()
  {
   string value="["; datetime from,to; bool first=true;
   for(int day=0;day<7;day++) for(uint index=0;
       SymbolInfoSessionTrade(_Symbol,(ENUM_DAY_OF_WEEK)day,index,from,to);index++)
     { if(!first)value+=","; first=false;
       value+=StringFormat("[%d,%I64d,%I64d]",day,(long)from,(long)to); }
   return value+"]";
  }
/*RTB_INPUT_SERIALIZER*/
/*RTB_OBSERVATION_SERIALIZER*/
bool RTBSHA256SelfTest(){RTBState saved;RTBSave(saved);string hex="";bool ok=true;
 string vectors[5]={/*RTB_SHA256_SELF_TEST_VECTORS*/};
 string expected[5]={"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
 "9f4390f8d30c2dd92ec9f095b65e2b9ae9b0a925a5258e241c9f1e910f734318",
 "b35439a4ac6f0948b6d6f9e3c6af0f5f590ce20f1bde7090ef7970686ec6738a",
 "7d3e74a05d7db15bce4ad9ec0658ea98e3f06eeecf16b4c6fff2da457ddc2f34",
 "ffe054fe7ae0cb6dc65c3af9b61d5209f439851db43d0ba5997337df154668eb"};
 for(int i=0;i<5;i++){RTBSHA256Init();RTBText(vectors[i]);
  if(!RTBSHA256Final(hex)||hex!=expected[i])ok=false;}
 if(StringFormat("%08x",(uint)0x80000000)!="80000000"||StringFormat("%08x",(uint)0xffffffff)!="ffffffff")ok=false;
 RTBRestore(saved);return ok;}
void RTBCapabilityCanary(){string frame=StringFormat(
 "RTB_ATTEST_DIAG|{\"schema\":\"rtb.attest-diag/v1\",\"event\":\"CAPABILITY\","
 "\"attempt_id\":\"%s\",\"reservation_sha256\":\"%s\"}",
 RTBJson(InpAttestationAttemptId),InpAttestationReservationSha256);
 while(StringLen(frame)<RTB_JOURNAL_PRINT_BUDGET)frame+=" ";
 if(StringLen(frame)==RTB_JOURNAL_PRINT_BUDGET)Print(frame);}
bool RTBAttestationInit()
  {
   if(StringLen(InpAttestationAttemptId)==0 || StringLen(InpAttestationAttemptId)>128 ||
      StringLen(InpAttestationReservationSha256)!=64) return false;
   g_rtb_count=0; g_rtb_daily_count=0; g_rtb_invalid=false;
   g_rtb_end_attempted=false; RTBSHA256Init();
   if(!RTBSHA256SelfTest()){RTBSelfTestFailedDiagnostic();return false;}
   RTBSHA256Init(); g_rtb_invalid=false;
   RTBCapabilityCanary();
   const uchar header[12]={0x52,0x54,0x42,0x54,0x49,0x43,0x4b,0,0,0,0,2};
   for(int i=0;i<12;i++) RTBPushByte(header[i]);
   if(!RTBSegmentInit()) return false;
   PrintFormat("RTB_ATTEST|{\"actual\":{\"account_margin_mode\":%d,"
               "\"inputs\":%s,\"period\":%d,\"sessions\":%s,\"symbol\":\"%s\","
               "\"terminal_build\":%d},\"attempt_id\":\"%s\","
               "\"domain\":\"rtb.tester.attestation\",\"event\":\"START\","
               "\"reservation_sha256\":\"%s\",\"schema_version\":2}",
               AccountInfoInteger(ACCOUNT_MARGIN_MODE),RTBInputJson(),(int)_Period,
               RTBSessionJson(),RTBJson(_Symbol),TerminalInfoInteger(TERMINAL_BUILD),
               RTBJson(InpAttestationAttemptId),InpAttestationReservationSha256);
   return true;
  }
bool RTBDailyExtrema(const MqlTick &tick){MqlDateTime p;
 if(!TimeToStruct((datetime)(tick.time_msc/1000),p)){g_rtb_invalid=true;return false;}
 string day=StringFormat("%04d-%02d-%02d",p.year,p.mon,p.day);int index=-1;
 for(int i=0;i<g_rtb_daily_count;i++)if(g_rtb_daily_day[i]==day){index=i;break;}
 if(index<0){if(g_rtb_daily_count>=2048){g_rtb_invalid=true;return false;}index=g_rtb_daily_count;
  while(index>0&&g_rtb_daily_day[index-1]>day){g_rtb_daily_day[index]=g_rtb_daily_day[index-1];
   g_rtb_daily_bid_min[index]=g_rtb_daily_bid_min[index-1];g_rtb_daily_bid_max[index]=g_rtb_daily_bid_max[index-1];
   g_rtb_daily_ask_min[index]=g_rtb_daily_ask_min[index-1];g_rtb_daily_ask_max[index]=g_rtb_daily_ask_max[index-1];index--;}
  g_rtb_daily_count++;g_rtb_daily_day[index]=day;g_rtb_daily_bid_min[index]=g_rtb_daily_bid_max[index]=tick.bid;
  g_rtb_daily_ask_min[index]=g_rtb_daily_ask_max[index]=tick.ask;return true;}
 g_rtb_daily_bid_min[index]=MathMin(g_rtb_daily_bid_min[index],tick.bid);
 g_rtb_daily_bid_max[index]=MathMax(g_rtb_daily_bid_max[index],tick.bid);
 g_rtb_daily_ask_min[index]=MathMin(g_rtb_daily_ask_min[index],tick.ask);
 g_rtb_daily_ask_max[index]=MathMax(g_rtb_daily_ask_max[index],tick.ask);return true;}
string RTBHexU64(const ulong value){string out="";string hex="0123456789abcdef";
 for(int shift=60;shift>=0;shift-=4)out+=StringSubstr(hex,(int)((value>>shift)&15),1);return out;}
string RTBHexDouble(const double value){RTBDoubleBits bits;bits.value=value;
 return RTBHexU64(bits.bits);}
bool RTBDailyExtremaFrames(){for(int i=0;i<g_rtb_daily_count;i++){string frame=StringFormat(
 "RTB_ATTEST|{\"attempt_id\":\"%s\",\"reservation_sha256\":\"%s\",\"event\":\"DAILY_EXTREMA\","
 "\"schema_version\":3,\"index\":%d,\"day\":\"%s\",\"bid_min\":\"%s\",\"bid_max\":\"%s\","
 "\"ask_min\":\"%s\",\"ask_max\":\"%s\"}",RTBJson(InpAttestationAttemptId),InpAttestationReservationSha256,
 i,g_rtb_daily_day[i],RTBHexDouble(g_rtb_daily_bid_min[i]),RTBHexDouble(g_rtb_daily_bid_max[i]),
 RTBHexDouble(g_rtb_daily_ask_min[i]),RTBHexDouble(g_rtb_daily_ask_max[i]));
 if(StringLen(frame)>RTB_JOURNAL_PRINT_BUDGET)return false;Print(frame);}return true;}
bool RTBAttestationTick(const MqlTick &tick)
  {
   if(g_rtb_invalid || (tick.flags&~RTB_ALLOWED_TICK_FLAG_MASK)!=0 ||
      tick.time_msc<0 || tick.time!=tick.time_msc/1000 ||
      !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) ||
      !MathIsValidNumber(tick.last) || !MathIsValidNumber(tick.volume_real))
     { g_rtb_invalid=true; return false; }
   RTBObserveDependencies();
   RTBPushCanonicalTick(tick);
   if(!RTBDailyExtrema(tick)||!RTBSegmentTick(tick)) return false;
   if(g_rtb_count==ULONG_MAX) { g_rtb_invalid=true; return false; }
   g_rtb_count++; return true;
  }
int RTBEstimateV2EndChars()
  { return 1100+g_rtb_daily_count*160; }
void RTBSelfTestFailedDiagnostic()
  {
   PrintFormat("RTB_ATTEST_DIAG|{\"schema\":\"rtb.attest-diag/v1\",\"event\":\"SELFTEST_FAILED\","
               "\"reason\":\"selftest_failed\",\"attempt_id\":\"%s\",\"reservation_sha256\":\"%s\"}",
               RTBJson(InpAttestationAttemptId),InpAttestationReservationSha256);
  }
void RTBAttestationDiagnostic(string reason,string hex)
  {
   PrintFormat("RTB_ATTEST_DIAG|{\"schema\":\"rtb.attest-diag/v1\",\"event\":\"END_FAILED\","
               "\"reason\":\"%s\",\"attempt_id\":\"%s\",\"reservation_sha256\":\"%s\","
               "\"g_rtb_invalid\":%s,\"g_rtb_sha_size\":%d,\"g_rtb_sha_total\":%I64u,"
               "\"g_rtb_count\":%I64u,\"hex_len\":%d,\"daily_count\":%d,\"print_limit\":%d}",
               reason,RTBJson(InpAttestationAttemptId),InpAttestationReservationSha256,
               (g_rtb_invalid?"true":"false"),g_rtb_sha_size,g_rtb_sha_total,g_rtb_count,
               StringLen(hex),g_rtb_daily_count,RTB_JOURNAL_PRINT_BUDGET);
  }
bool RTBAttestationEnd()
  {
   string hex="";
   if(g_rtb_end_attempted) { RTBAttestationDiagnostic("already_ended",hex); return false; }
   g_rtb_end_attempted=true;
   if(g_rtb_invalid) { RTBAttestationDiagnostic("invalid",hex); return false; }
   if(!RTBObservationsReady())
     { RTBAttestationDiagnostic("observations_not_ready",hex); return false; }
   if(!RTBSegmentFinish()) { RTBAttestationDiagnostic("segment_finish",hex); return false; }
   if(!RTBSHA256Final(hex))
     {
      if(g_rtb_sha_final_failure==1)
        RTBAttestationDiagnostic("sha256_final_invalid_or_bitlength",hex);
      else if(g_rtb_sha_final_failure==2) RTBAttestationDiagnostic("sha256_final_size",hex);
      else RTBAttestationDiagnostic("sha256_final_hex_len",hex);
      return false;
     }
   if(!RTBDailyExtremaFrames())
     { RTBAttestationDiagnostic("end_print_failed",hex); return false; }
   string frame=StringFormat("RTB_ATTEST|{\"attempt_id\":\"%s\",\"count\":%I64u,"
               "\"digest\":\"%s\",\"domain\":\"rtb.tester.attestation\",\"event\":\"END\","
               "\"observations\":%s,\"reservation_sha256\":\"%s\",\"schema_version\":3,"
               "\"daily_extrema_count\":%d}",RTBJson(InpAttestationAttemptId),g_rtb_count,hex,
               RTBObservationJson(),InpAttestationReservationSha256,g_rtb_daily_count);
   if(StringLen(frame)>RTB_JOURNAL_PRINT_BUDGET)
     { RTBAttestationDiagnostic("end_print_failed",hex); return false; }
   Print(frame); return true;
  }
"""

# Each source vector is rendered as one complete MQL literal. Keeping the
# delimiters with their content prevents Python source-line wrapping from
# leaving a dangling MQL quote in the generated initializer.
_MQL_SHA256_SELF_TEST_VECTORS = ",".join(
    f'"{value}"' for value in ("abc", "a" * 55, "a" * 56, "a" * 63, "a" * 64)
)
_MQL_SOURCE = _MQL_SOURCE_TEMPLATE.replace(
    "/*RTB_SHA256_SELF_TEST_VECTORS*/", _MQL_SHA256_SELF_TEST_VECTORS
)


class TickAttestationError(ValueError):
    """The observed stream or its in-band identity is not decisive."""


class TickSegmentDivergence(TickAttestationError):
    def __init__(self, index: int, classification: str, fields: tuple[str, ...]) -> None:
        self.index, self.classification, self.fields = index, classification, fields
        super().__init__(
            "owned MQL stream differs from CopyTicksRange "
            f"(classification={classification}, differing_fields={list(fields)}, "
            f"first_divergent_segment={index})"
        )


@dataclass(frozen=True, slots=True)
class MarketDivergenceEvidence:
    """Validated mismatch with conservative reachability and bounded localization."""

    source: TickStreamEvidence
    independent: TickStreamEvidence
    reachability: tuple[object, ...]
    localization: dict[str, object] = field(default_factory=lambda: {
        "status": "unavailable", "reason": "segment_evidence_unavailable", "segments": [],
    })


class ValidMarketDivergence(TickAttestationError):
    """A content mismatch after structural, identity, and completeness checks."""

    def __init__(
        self,
        evidence: MarketDivergenceEvidence,
        observations: tuple[DependencyObservation, ...] = (),
    ) -> None:
        super().__init__("validated market tick divergence")
        self.evidence = evidence
        self.observations = observations


def extract_attestation_frames(lines: Iterable[str]) -> tuple[str, ...]:
    """Strip MT5's journal prefix while preserving the canonical frame bytes."""
    frames: list[str] = []
    for line in lines:
        offset = line.find(_PREFIX)
        if offset < 0:
            continue
        frame = line[offset:]
        if _PREFIX in frame[len(_PREFIX) :]:
            raise TickAttestationError("journal line contains multiple attestation frames")
        frames.append(frame)
    return tuple(frames)


def attestation_capability_ready(
    appended: bytes, *, attempt_id: str, reservation_sha256: str,
) -> bool:
    """Accept only the exact 4000-character owned startup capability canary."""
    try:
        lines = decode_owned_journal(appended).splitlines()
    except TickAttestationError:
        return False
    found = 0
    for line in lines:
        offset = line.find(_DIAG_PREFIX)
        if offset < 0 or line.find(_DIAG_PREFIX, offset + len(_DIAG_PREFIX)) >= 0:
            continue
        frame = line[offset:]
        if len(frame) != _MQL_JOURNAL_PRINT_BUDGET:
            continue
        try:
            payload = json.loads(frame[len(_DIAG_PREFIX) :], object_pairs_hook=_unique_object)
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if payload == {
            "schema": "rtb.attest-diag/v1", "event": "CAPABILITY",
            "attempt_id": attempt_id, "reservation_sha256": reservation_sha256,
        }:
            found += 1
    return found == 1


def extract_attestation_diagnostics(
    lines: bytes | Iterable[str], *, attempt_id: str, reservation_sha256: str,
) -> tuple[str, ...]:
    """Return bounded END failure reasons from exact owned diagnostic frames only."""
    if isinstance(lines, bytes):
        try:
            lines = decode_owned_journal(lines).splitlines()
        except TickAttestationError:
            return ()
    reasons: list[str] = []
    for line in lines:
        offset = line.find(_DIAG_PREFIX)
        if offset < 0 or line.find(_DIAG_PREFIX, offset + len(_DIAG_PREFIX)) >= 0:
            continue
        try:
            payload = json.loads(
                line[offset + len(_DIAG_PREFIX) :],
                object_pairs_hook=_unique_object,
                parse_constant=_reject_nonfinite,
            )
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if (
            not isinstance(payload, dict)
            or (payload.get("attempt_id"), payload.get("reservation_sha256"))
            != (attempt_id, reservation_sha256)
            or payload.get("event") != "END_FAILED"
            or payload.get("schema") != "rtb.attest-diag/v1"
        ):
            continue
        reason = payload.get("reason")
        if isinstance(reason, str) and re.fullmatch(r"[a-z0-9_]+", reason):
            reasons.append(reason[:64])
            if len(reasons) == 16:
                break
    return tuple(reasons)


def decode_owned_journal(raw: bytes) -> str:
    """Decode the two encodings emitted by owned MT5 tester journals."""
    try:
        return raw.decode("utf-16-le") if b"\x00" in raw else raw.decode("utf-8")
    except UnicodeError as exc:
        raise TickAttestationError("same-spawn journal encoding is invalid") from exc


def _parse_owned_tick_segments(
    raw: bytes, *, attempt_id: str, reservation_sha256: str, symbol: str,
    timeframe: str, start: datetime, end: datetime,
) -> object:
    from rtb.tester.tick_divergence import (
        TICK_SEGMENT_EVIDENCE_SCHEMA,
        TickSegmentEvidence,
        TickSegmentStreamEvidence,
    )
    values: list[dict[str, object]] = []
    for line in decode_owned_journal(raw).splitlines():
        if _SEGMENT_PREFIX not in line:
            continue
        if line.count(_SEGMENT_PREFIX) != 1:
            raise TickAttestationError("owned tick segment frame sequence is ambiguous")
        try:
            value = json.loads(
                line.partition(_SEGMENT_PREFIX)[2], object_pairs_hook=_unique_object,
                parse_constant=_reject_nonfinite)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise TickAttestationError("owned tick segment frame is malformed") from exc
        if not isinstance(value, dict):
            raise TickAttestationError("owned tick segment frame is malformed")
        identity = (value.get("attempt_id"), value.get("reservation_sha256"))
        if any(not isinstance(part, str) or not part for part in identity):
            raise TickAttestationError("owned tick segment identity is malformed")
        if identity != (attempt_id, reservation_sha256):
            continue
        if len(values) >= 2050:
            raise TickAttestationError("owned tick segment frame sequence is ambiguous")
        values.append(value)
    if len(values) < 3:
        raise TickAttestationError("owned tick segment frame sequence is incomplete")
    opened, *body, closed = values
    common = {"schema": _SEGMENT_FRAME_SCHEMA, "attempt_id": attempt_id,
              "reservation_sha256": reservation_sha256}
    expected_start = {
        **common, "event": "START", "symbol": symbol,
        "period": _MT5_PERIOD_CODES.get(timeframe),
        "start_msc": _epoch_milliseconds(start), "end_msc": _epoch_milliseconds(end),
    }
    if opened != expected_start or closed != {
        **common, "event": "END", "segments": len(body)
    }:
        raise TickAttestationError("owned tick segment scope or END differs")
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    segments = []
    for index, value in enumerate(body):
        fields = value.get("fields")
        if (set(value) != {*common, "event", "index", "start_msc", "end_msc", "count",
                           "ordered_digest", "multiset_digest", "fields"}
                or any(value.get(key) != expected for key, expected in common.items())
                or value.get("event") != "SEGMENT" or value.get("index") != index
                or not isinstance(fields, dict)
                or set(fields) != set(CANONICAL_TICK_FIELDS)):
            raise TickAttestationError("owned tick segment identity or fields differ")
        try:
            start_text, end_text = (
                (epoch + timedelta(milliseconds=value[key])).isoformat().replace("+00:00", "Z")
                for key in ("start_msc", "end_msc"))
            segments.append(TickSegmentEvidence(
                start_text, end_text, value["count"], value["ordered_digest"],
                value["multiset_digest"],
                {name: tuple(fields[name]) for name in CANONICAL_TICK_FIELDS}))
        except (KeyError, TypeError, OverflowError) as exc:
            raise TickAttestationError("owned tick segment components are malformed") from exc
    return TickSegmentStreamEvidence(
        TICK_SEGMENT_EVIDENCE_SCHEMA, symbol, timeframe,
        start.isoformat().replace("+00:00", "Z"), end.isoformat().replace("+00:00", "Z"),
        tuple(segments))


def instrument_mql_lifecycle(
    source: str,
    *,
    generation_input_sha256: str,
    inputs: Mapping[str, str] | None = None,
    dependencies: Iterable[MqlDependencyProbe] = (),
    run_timeframe: str | None = None,
) -> str:
    """Add the audited observer before source hashing and compilation.

    The user lifecycle is renamed, not textually patched inside its body.  The fixed
    wrappers are therefore the only lifecycle entry points and cannot be skipped by
    an early return in generated code.
    """
    if len(generation_input_sha256) != 64 or set(generation_input_sha256) - _DIGEST:
        raise TickAttestationError("generation input digest is malformed")
    if has_relative_declarations(source):
        # Relative authored bytes are not a concrete plan. Authenticate every
        # supplied probe against this RUN before generating any observer text.
        dependencies = tuple(dependencies)
        expected, _manifest = parse_mql_dependency_plan(source, run_timeframe=run_timeframe)
        if dependencies != expected:
            raise TickAttestationError("relative instrumentation probes differ from the RUN plan")
    if "RTBAttestation" in source or "InpAttestation" in source:
        raise TickAttestationError("generated source attempted to inject attestation")
    if not has_complete_lifecycle(source):
        raise TickAttestationError("generated source requires one complete lifecycle")
    init_pattern, tick_pattern, deinit_pattern = LIFECYCLE_PATTERNS
    renamed = init_pattern.sub("int RTBUserOnInit()", source)
    renamed = tick_pattern.sub("void RTBUserOnTick()", renamed)
    renamed = deinit_pattern.sub("void RTBUserOnDeinit(const int reason)", renamed)
    observer = mql_tick_attestation_source(inputs, dependencies=dependencies)
    wrappers = """
bool g_rtb_attestation_enabled=false;
int OnInit(){
 g_rtb_attestation_enabled=(StringLen(InpAttestationAttemptId)>0 ||
                            StringLen(InpAttestationReservationSha256)>0);
 if(g_rtb_attestation_enabled && !RTBAttestationInit()) return INIT_FAILED;
 return RTBUserOnInit();}
void OnTick(){
 if(g_rtb_attestation_enabled){MqlTick tick;
  if(!SymbolInfoTick(_Symbol,tick)||!RTBAttestationTick(tick)) return;}
 RTBUserOnTick();}
void OnDeinit(const int reason){
 if(g_rtb_attestation_enabled){
  bool ok=RTBAttestationEnd();
 }
 RTBUserOnDeinit(reason);}
"""
    return (
        f"// RTB_GENERATION_INPUT_SHA256={generation_input_sha256}\n"
        + observer
        + "\n"
        + renamed
        + "\n"
        + wrappers
    )


@dataclass(frozen=True, slots=True)
class TickRecord:
    time: int
    time_msc: int
    bid: float
    ask: float
    last: float
    volume: int
    volume_real: float
    flags: int


@dataclass(frozen=True, slots=True)
class DailyBidExtrema:
    """One bounded UTC-day bid/ask envelope, never retained tick payload."""

    day: str
    bid_min: float
    bid_max: float
    ask_min: float
    ask_max: float


@dataclass(frozen=True, slots=True)
class TickStreamEvidence:
    payload: bytes | None
    count: int
    digest: str
    segment_evidence_json: str | None = None
    daily_bid_extrema: tuple[DailyBidExtrema, ...] = ()


@dataclass(frozen=True, slots=True)
class IndependentTickEvidenceReader:
    """Explicit capability for a raw-reading boundary that hashes in-stream.

    A plain callback must still return raw CopyTicksRange rows.  This wrapper
    is intentionally required before precomputed evidence can cross the
    attestation boundary, preventing arbitrary request-echo lambdas from
    masquerading as an independent observation.
    """

    reader: Any
    supports_segment_comparison: bool = False

    def __call__(
        self, symbol: str, start: datetime, end: datetime, flags: int,
        timeframe: str | None = None, *, owned_segments: object | None = None,
    ) -> TickStreamEvidence:
        if owned_segments is not None:
            evidence = self.reader(
                symbol, start, end, flags, timeframe, owned_segments=owned_segments)
        else:
            evidence = (self.reader(symbol, start, end, flags, timeframe)
                        if timeframe is not None else self.reader(symbol, start, end, flags))
        if not isinstance(evidence, TickStreamEvidence):
            raise TickAttestationError("independent tick reader returned no canonical evidence")
        if (
            type(evidence.count) is not int
            or evidence.count < 0
            or not isinstance(evidence.digest, str)
            or len(evidence.digest) != 64
            or any(char not in "0123456789abcdef" for char in evidence.digest)
        ):
            raise TickAttestationError("independent tick evidence is malformed")
        if (
            evidence.payload is not None
            and hashlib.sha256(evidence.payload).hexdigest() != evidence.digest
        ):
            raise TickAttestationError("independent tick evidence payload digest differs")
        _validate_daily_bid_extrema(evidence.daily_bid_extrema)
        return evidence


@dataclass(frozen=True, slots=True)
class DependencyObservation:
    indicator: str
    timeframe: str
    source_open: str
    source_close: str
    available: bool
    decision_server_time: str
    available_warmup_bars: int

    def canonical_payload(self) -> dict[str, object]:
        text = (
            self.indicator,
            self.timeframe,
            self.source_open,
            self.source_close,
            self.decision_server_time,
        )
        if any(not value.strip() for value in text) or type(self.available) is not bool:
            raise TickAttestationError("dependency observation is incomplete")
        try:
            opened, closed, decision = map(
                datetime.fromisoformat,
                (self.source_open, self.source_close, self.decision_server_time),
            )
        except ValueError as exc:
            raise TickAttestationError("dependency boundary is malformed") from exc
        if not opened < closed <= decision:
            raise TickAttestationError("dependency boundary is out of order or future")
        warmup = _integer(
            self.available_warmup_bars, low=0, high=(1 << 63) - 1, field="available_warmup_bars"
        )
        return {
            "available": self.available,
            "available_warmup_bars": warmup,
            "decision_server_time": self.decision_server_time,
            "indicator": self.indicator,
            "source_close": self.source_close,
            "source_open": self.source_open,
            "timeframe": self.timeframe,
        }


@dataclass(frozen=True, slots=True)
class MqlDependencyProbe:
    indicator: str
    timeframe: str
    handle: str
    buffer: int
    shift: int


@dataclass(slots=True)
class IndependentRunObserver:
    """Read same-spawn journal frames and independently reproduce delivered ticks."""

    journal_path: Path | JournalAppendReader
    copy_ticks_range: Any
    symbol: str
    selection_flags: int
    reservation_sha256: str
    attempt_id: str
    requested_model: int
    manifest: tuple[tuple[str, str, int], ...]
    before: bytes = b""
    journal_mode: str = "append"
    expected_configuration: object | None = None
    expected_inputs: object | None = None
    progress: Any = None
    progress_activity_id: str | None = None
    _progress_ordinal: int = 0
    _verified: tuple[tuple[object, ...], TickStreamEvidence] | None = field(
        default=None, init=False, repr=False)

    def begin(self, baseline: bytes | None = None) -> None:
        self._verified = None
        if self.journal_mode not in {"append", "replace"}:
            raise TickAttestationError("same-spawn journal mode is invalid")
        if isinstance(self.journal_path, JournalAppendReader):
            self.journal_path.begin()
            self.before = b""
            return
        if self.journal_mode == "replace":
            self.before = b""
            return
        path = self.journal_path
        self.before = (
            baseline if baseline is not None else (path.read_bytes() if path.exists() else b"")
        )

    def append_bytes(self) -> bytes:
        if isinstance(self.journal_path, JournalAppendReader):
            return self.journal_path.read_bytes()
        after = self.journal_path.read_bytes()
        if not after.startswith(self.before):
            raise TickAttestationError("same-spawn journal prefix was rewritten")
        return after[len(self.before) :]

    def frames(self) -> tuple[str, ...]:
        lines = decode_owned_journal(self.append_bytes()).splitlines()
        frames = extract_attestation_frames(lines)
        return tuple(
            frame
            for frame in frames
            if (
                _canonical_payload(frame).get("attempt_id"),
                _canonical_payload(frame).get("reservation_sha256"),
            )
            == (self.attempt_id, self.reservation_sha256)
        )

    def observed_payloads(self) -> tuple[Mapping[str, object], Mapping[str, object]]:
        deadline = time.monotonic() + 5.0
        while True:
            try:
                logical = reconstruct_owned_attestation(
                    self.append_bytes(), attempt_id=self.attempt_id,
                    reservation_sha256=self.reservation_sha256,
                )
                return tuple(map(_canonical_payload, logical))  # type: ignore[return-value]
            except TickAttestationError as exc:
                if time.monotonic() >= deadline:
                    raise exc
                time.sleep(0.05)

    def effective_configuration(self) -> object:
        from rtb.tester.receipt import EffectiveTesterConfiguration

        start, _end = self.observed_payloads()
        if isinstance(self.expected_configuration, EffectiveTesterConfiguration):
            self._verify_actual(start)
            return self.expected_configuration
        payload = start.get("effective")
        if not isinstance(payload, dict):
            raise TickAttestationError("START lacks independent effective configuration")
        try:
            if isinstance(payload.get("sessions"), list):
                payload = {**payload, "sessions": tuple(payload["sessions"])}
            return EffectiveTesterConfiguration(**payload)
        except TypeError as exc:
            raise TickAttestationError("START effective configuration is incomplete") from exc

    def effective_inputs(self) -> object:
        from rtb.tester.receipt import EffectiveRunInputs

        start, _end = self.observed_payloads()
        if isinstance(self.expected_inputs, EffectiveRunInputs):
            self._verify_actual(start)
            self.verify()
            return self.expected_inputs
        payload = start.get("run_inputs")
        if not isinstance(payload, dict):
            raise TickAttestationError("START lacks independent effective run inputs")
        try:
            value = EffectiveRunInputs(**payload)
            value.require_canonical()
            return value
        except TypeError as exc:
            raise TickAttestationError("START effective run inputs are incomplete") from exc

    def _verification_scope(self) -> tuple[object, ...]:
        return (
            self.attempt_id, self.reservation_sha256, self.symbol, self.selection_flags,
            self.requested_model, self.manifest, self.expected_inputs,
            self.expected_configuration, self.before, self.journal_mode,
            id(self.journal_path), id(self.copy_ticks_range),
            hashlib.sha256(self.append_bytes()).digest(),
        )

    def verify(self) -> tuple[TickStreamEvidence, tuple[DependencyObservation, ...]]:
        previous = self._verified
        if previous is None:
            self.observed_payloads()  # Preserve the existing delayed-END admission.
        scope = self._verification_scope()
        if previous is not None and previous[0] != scope:
            raise TickAttestationError("independent verification scope changed")
        start, end = self.observed_payloads()
        self._verify_actual(start)
        run_inputs = start.get("run_inputs")
        if not isinstance(run_inputs, dict) and self.expected_inputs is not None:
            run_inputs = {
                "window_from_utc": getattr(self.expected_inputs, "window_from_utc", None),
                "window_to_utc": getattr(self.expected_inputs, "window_to_utc", None),
            }
        if not isinstance(run_inputs, dict):
            raise TickAttestationError("START lacks independently observed run inputs")
        # Despite the `_utc` names, these are the tester's server dates (e.g.
        # `2022-01-01T00:00:00Z` from `from_date`), and MT5's Python API reads its
        # bounds in that same broker-server wall time; the domains agree, so no
        # clock conversion belongs here (measured 2026-11-05, live tick = UTC + 2 h).
        try:
            start_utc = datetime.fromisoformat(str(run_inputs["window_from_utc"]))
            end_utc = datetime.fromisoformat(str(run_inputs["window_to_utc"]))
        except (KeyError, ValueError) as exc:
            raise TickAttestationError("START run window is malformed") from exc
        owned_count, owned_digest = end.get("count"), end.get("digest")
        if (
            type(owned_count) is not int
            or not 0 <= owned_count <= (1 << 64) - 1
            or not isinstance(owned_digest, str)
            or len(owned_digest) != 64
            or any(char not in _DIGEST for char in owned_digest)
        ):
            raise TickAttestationError("owned MQL stream identity is malformed")
        timeframe = getattr(self.expected_inputs, "period", None)
        owned_segments = None
        if (timeframe is not None
                and isinstance(self.copy_ticks_range, IndependentTickEvidenceReader)
                and self.copy_ticks_range.supports_segment_comparison):
            from rtb.tester.tick_divergence import compare_tick_segment_evidence

            owned_segments = _parse_owned_tick_segments(
                self.append_bytes(), attempt_id=self.attempt_id,
                reservation_sha256=self.reservation_sha256, symbol=self.symbol,
                timeframe=timeframe, start=start_utc, end=end_utc)
            compare_tick_segment_evidence(owned_segments, owned_segments)
            if sum(segment.count for segment in owned_segments.segments) != owned_count:
                raise TickAttestationError("owned tick segment count differs from aggregate")

        def read(timeframe: str | None) -> TickStreamEvidence:
            if self.progress is not None:
                if not self.progress_activity_id:
                    raise TickAttestationError("tick progress activity identity is missing")
                self._progress_ordinal += 1
                self.progress.begin(
                    activity_id=f"{self.progress_activity_id}:{self._progress_ordinal}",
                    phase="INDEPENDENT_TICK_EVIDENCE", unit="canonical_ticks", total_units=None,
                )
            captured = copy_ticks_range_evidence(
                self.copy_ticks_range, symbol=self.symbol, start_utc=start_utc,
                end_utc=end_utc, selection_flags=self.selection_flags, timeframe=timeframe,
                owned_segments=owned_segments,
            )
            if self.progress is not None:
                self.progress.advance(captured.count, total_units=captured.count)
            return captured

        # The final aggregate is always fresh and is never replaced by a recapture.
        stream = read(timeframe if previous is None or owned_segments is not None else None)
        unavailable_reason = "segment_evidence_unavailable"
        if previous is not None:
            rich = previous[1]
            if (stream.count, stream.digest) != (rich.count, rich.digest):
                # One diagnostic-only recapture, bound to the frozen final identity.
                try:
                    rich = read(timeframe)
                except Exception as exc:
                    rich = None
                    unavailable_reason = f"rich_recapture_failed:{type(exc).__name__}"
                if rich is not None and (rich.count, rich.digest) != (stream.count, stream.digest):
                    rich = None
                    unavailable_reason = "rich_recapture_identity_mismatch"
                elif rich is not None and rich.segment_evidence_json is None:
                    unavailable_reason = "rich_recapture_segments_unavailable"
            stream = replace(
                stream, segment_evidence_json=(rich.segment_evidence_json if rich else None))
        market_divergence: MarketDivergenceEvidence | None = None
        if (owned_count, owned_digest) != (stream.count, stream.digest):
            diagnostic = (f", localization=unavailable reason={unavailable_reason}"
                          if unavailable_reason != "segment_evidence_unavailable" else "")
            owned_segments_json = None
            localization: dict[str, object] = {
                "status": "unavailable", "reason": unavailable_reason, "segments": [],
            }
            if owned_digest != stream.digest and stream.segment_evidence_json is not None:
                try:
                    from rtb.tester.tick_divergence import (
                        compare_tick_segment_evidence,
                        parse_tick_segment_evidence_json,
                    )
                    owned_segments = _parse_owned_tick_segments(
                        self.append_bytes(), attempt_id=self.attempt_id,
                        reservation_sha256=self.reservation_sha256, symbol=self.symbol,
                        timeframe=getattr(self.expected_inputs, "period", ""),
                        start=start_utc, end=end_utc)
                    comparison = compare_tick_segment_evidence(
                        owned_segments,
                        parse_tick_segment_evidence_json(stream.segment_evidence_json),
                    )
                    if comparison.classification == "MATCH":
                        raise ValueError("aggregate and segment evidence contradict")
                    owned_segments_json = owned_segments.canonical_json()
                    localization = {
                        "status": "localized", "classification": comparison.classification,
                        "segments": [{
                            "start_utc": segment.start_utc, "end_utc": segment.end_utc,
                            "classification": difference.classification,
                            "differing_fields": list(difference.differing_fields),
                        } for segment, difference in zip(
                            owned_segments.segments, comparison.segments, strict=True)
                            if difference.classification != "MATCH"],
                    }
                    fields = sorted({field for item in comparison.segments
                                     for field in item.differing_fields})
                    classification = ("ORDER" if comparison.classification == "REORDER"
                                      else "CONTENT")
                    diagnostic = (
                        f", classification={classification}, differing_fields={fields}, "
                        f"first_divergent_segment={comparison.first_divergent_segment}, "
                        f"divergent_segment_count={comparison.divergent_segment_count}")
                except ValueError:
                    diagnostic = ", segment_diagnostic=unavailable"
            if owned_count == stream.count and "daily_bid_extrema" in end:
                market_divergence = _market_divergence_evidence(
                    owned_count=owned_count,
                    owned_digest=owned_digest,
                    owned_extrema=end["daily_bid_extrema"],
                    independent=stream,
                    owned_segments_json=owned_segments_json, localization=localization,
                )
            else:
                raise TickAttestationError(
                    "owned MQL stream differs from CopyTicksRange "
                    f"(owned_count={owned_count}, independent_count={stream.count}, "
                    f"count_delta={owned_count - stream.count:+d}, "
                    f"owned_digest={owned_digest}, independent_digest={stream.digest}{diagnostic})"
                )
        raw = end.get("observations")
        if not isinstance(raw, list):
            raise TickAttestationError("END dependency observations are absent")
        try:
            observations = tuple(DependencyObservation(**item) for item in raw)
            payloads = tuple(item.canonical_payload() for item in observations)
        except (TypeError, ValueError) as exc:
            raise TickAttestationError("END dependency observations are malformed") from exc
        expected = tuple((name, timeframe, warmup) for name, timeframe, warmup in self.manifest)
        actual = tuple(
            (item.indicator, item.timeframe, item.available_warmup_bars) for item in observations
        )
        if len(actual) != len(expected) or any(
            (name, timeframe) != actual[index][:2] or actual[index][2] < warmup
            for index, (name, timeframe, warmup) in enumerate(expected)
        ):
            raise TickAttestationError("observed dependency plan differs or lacks warm-up")
        assert len(payloads) == len(observations)
        if self._verification_scope() != scope:
            raise TickAttestationError("independent verification scope changed")
        if market_divergence is not None:
            raise ValidMarketDivergence(market_divergence, observations)
        self._verified = (scope, stream) if timeframe is not None else None
        return stream, observations

    def _verify_actual(self, start: Mapping[str, object]) -> None:
        from rtb.tester.receipt import EffectiveRunInputs, EffectiveTesterConfiguration

        actual = start.get("actual")
        if not isinstance(actual, dict):
            if self.expected_configuration is not None or self.expected_inputs is not None:
                raise TickAttestationError("START lacks independently observed runtime facts")
            return
        expected_inputs = self.expected_inputs
        if expected_inputs is not None:
            if not isinstance(expected_inputs, EffectiveRunInputs):
                raise TickAttestationError("expected run authority is malformed")
            try:
                parameters = json.loads(expected_inputs.parameters_json)
                period = expected_inputs.period
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                raise TickAttestationError("expected run authority is malformed") from exc
            if not _observed_inputs_match(actual.get("inputs"), parameters) or actual.get(
                "period"
            ) != _MT5_PERIOD_CODES.get(period):
                raise TickAttestationError("observed parameters or period differ from authority")
        expected = self.expected_configuration
        if expected is None:
            return
        if not isinstance(expected, EffectiveTesterConfiguration):
            raise TickAttestationError("expected profile authority is malformed")
        margin_mode = {"netting": 0, "exchange": 1, "hedging": 2}.get(
            expected.account_mode.casefold()
        )
        checks = {
            "symbol": expected.symbol,
            "terminal_build": expected.terminal_build,
            "account_margin_mode": margin_mode,
        }
        mismatches = tuple(
            f"{key}(expected={value!r}, observed={actual.get(key)!r})"
            for key, value in checks.items()
            if actual.get(key) != value
        )
        if mismatches:
            raise TickAttestationError(
                "observed terminal facts differ from profile authority "
                f"(mismatches=[{', '.join(mismatches)}])"
            )
        sessions = actual.get("sessions")
        if not isinstance(sessions, list) or not sessions:
            raise TickAttestationError("observed terminal sessions are absent")


def parse_mql_dependency_plan(
    source: str,
    *,
    run_timeframe: str | None = None,
) -> tuple[tuple[MqlDependencyProbe, ...], tuple[tuple[str, str, int], ...]]:
    """Resolve authored declarations into this RUN's concrete causal evidence."""
    try:
        declarations = parse_dependency_declarations(source)
    except ValueError as exc:
        raise TickAttestationError(str(exc)) from exc
    relative = any(d[1] == "PERIOD_CURRENT" for d in declarations)
    if relative and (
        type(run_timeframe) is not str or run_timeframe not in CAUSAL_TIMEFRAME_SECONDS
    ):
        raise TickAttestationError("relative dependency plan requires a supported RUN timeframe")
    parsed = tuple(
        (indicator, "PERIOD_" + run_timeframe if period == "PERIOD_CURRENT" else period,
         handle, buffer, shift, warmup)
        for indicator, period, handle, buffer, shift, warmup in declarations
    )
    probes = tuple(
        MqlDependencyProbe(indicator, timeframe, handle, buffer, shift)
        for indicator, timeframe, handle, buffer, shift, _warmup in parsed
    )
    manifest = tuple(
        (indicator, timeframe.removeprefix("PERIOD_"), warmup)
        for indicator, timeframe, _handle, _buffer, _shift, warmup in parsed
    )
    try:
        require_valid_causal_manifest(manifest)
    except ValueError as exc:
        raise TickAttestationError(f"professional dependency plan is invalid: {exc}") from exc
    return probes, manifest


def mql_tick_attestation_source(
    inputs: Mapping[str, str] | None = None,
    *,
    dependencies: Iterable[MqlDependencyProbe] = (),
) -> str:
    """Return the deterministic MQL implementation paired with this verifier."""
    fields = inputs or {}
    pieces: list[str] = []
    for name in sorted(fields):
        kind = fields[name]
        if not name.isidentifier() or kind not in {"bool", "double", "int", "long", "string"}:
            raise TickAttestationError("unsupported MQL input declaration")
        expression = {
            "bool": f'({name}?"true":"false")',
            # 17 significant digits round-trip every IEEE double exactly; the old
            # DoubleToString(v,17) prints 16 FIXED decimals (measured on MT5
            # build 6230), which truncates tiny values with long tails.
            "double": f'StringFormat("%.17g",{name})',
            "int": f"IntegerToString({name})",
            "long": f"IntegerToString({name})",
            "string": f'"\\""+RTBJson({name})+"\\""',
        }[kind]
        pieces.append(f'"\\"{name}\\":"+{expression}')
    body = '+","+'.join(pieces) if pieces else '""'
    serializer = f'string RTBInputJson() {{ return "{{"+{body}+"}}"; }}'
    observations: list[str] = []
    for index, dependency in enumerate(dependencies):
        if (
            not dependency.indicator.isidentifier()
            or dependency.timeframe not in _MQL_TIMEFRAMES
            or not dependency.handle.isidentifier()
            or type(dependency.buffer) is not int
            or dependency.buffer < 0
            or type(dependency.shift) is not int
            or dependency.shift < 1
        ):
            raise TickAttestationError("unsupported MQL dependency declaration")
        duration = _CAUSAL_FIXED_SECONDS.get(dependency.timeframe)
        duration_check = f"closed-opened!={duration}||" if duration is not None else ""
        observations.append(
            f'bool g_rtb_seen{index}=false; string g_rtb_obs{index}=""; '
            f"bool RTBReadDependency{index}(double &value){{ datetime decision=TimeCurrent(); "
            f"datetime opened=iTime(_Symbol,{dependency.timeframe},{dependency.shift}); "
            f"datetime closed=iTime(_Symbol,{dependency.timeframe},{dependency.shift}-1); "
            f"int warmup=BarsCalculated({dependency.handle}); "
            f"double observed[1]; if({dependency.handle}==INVALID_HANDLE||opened<=0||"
            f"closed<=opened||{duration_check}"
            f"closed>decision||"
            f"warmup<0||CopyBuffer({dependency.handle},{dependency.buffer},{dependency.shift},1,observed)!=1||"
            f"observed[0]==EMPTY_VALUE||!MathIsValidNumber(observed[0]))"
            f"{{return false;}} "
            f'g_rtb_obs{index}="{{\\"available\\":true,\\"available_warmup_bars\\":"+IntegerToString(warmup)+'
            f'",\\"decision_server_time\\":\\""+RTBIso(decision)+'
            f'"\\",\\"indicator\\":\\"{dependency.indicator}\\",\\"source_close\\":\\""+'
            f'RTBIso(closed)+"\\",\\"source_open\\":\\""+'
            f"RTBIso(opened)+"
            f'"\\",\\"timeframe\\":\\"{dependency.timeframe.removeprefix("PERIOD_")}\\"}}"; '
            f"value=observed[0]; g_rtb_seen{index}=true; return true;}}"
        )
    ready = "&&".join(f"g_rtb_seen{i}" for i, _ in enumerate(observations)) or "true"
    observe = " ".join(
        f"if(!g_rtb_seen{i}){{double value; if(!RTBReadDependency{i}(value)) ready=false;}}"
        for i, _ in enumerate(observations)
    )
    joined = '+","+'.join(f"g_rtb_obs{i}" for i, _ in enumerate(observations)) or '""'
    observation_serializer = " ".join(observations) + (
        f" bool RTBObserveDependencies(){{bool ready=true; {observe} return ready;}} "
        f" bool RTBObservationsReady(){{return {ready};}} "
        f'string RTBObservationJson(){{return "["+{joined}+"]";}}'
    )
    return (
        _MQL_SOURCE.replace(_MQL_TICK_FLAG_MASK_TOKEN, f"0x{_ALLOWED_TICK_FLAG_MASK:X}")
        .replace("/*RTB_INPUT_SERIALIZER*/", serializer)
        .replace("/*RTB_OBSERVATION_SERIALIZER*/", observation_serializer)
    )


def copy_ticks_range_evidence(
    copy_ticks_range: object,
    *,
    symbol: str,
    start_utc: datetime,
    end_utc: datetime,
    selection_flags: int,
    timeframe: str | None = None,
    carry_forward: MqlTickCarryForward | None = None,
    owned_segments: object | None = None,
) -> TickStreamEvidence:
    """Build evidence for one end-exclusive window using inclusive CopyTicksRange."""
    provider_start, provider_end = provider_inclusive_tick_bounds(start_utc, end_utc)
    if type(selection_flags) is not int or selection_flags not in {-1, 1, 2}:
        raise TickAttestationError("selection_flags is not an official COPY_TICKS value")
    flags = selection_flags
    rows = (
        copy_ticks_range(symbol, provider_start, provider_end, flags, timeframe,
                         owned_segments=owned_segments)
        if isinstance(copy_ticks_range, IndependentTickEvidenceReader)
        else copy_ticks_range(symbol, provider_start, provider_end, flags)  # type: ignore[operator]
    )
    if isinstance(rows, TickStreamEvidence):
        if not isinstance(copy_ticks_range, IndependentTickEvidenceReader):
            raise TickAttestationError("CopyTicksRange must return raw tick rows")
        return rows
    if rows is None:
        raise TickAttestationError("CopyTicksRange failed")
    from rtb.tester.mql_tick_reader import MqlTickCarryForward

    reader = MqlTickCarryForward() if carry_forward is None else carry_forward
    rows = reader.apply(rows)
    start_msc = _epoch_milliseconds(provider_start)
    end_msc = _epoch_milliseconds(provider_end)
    if getattr(getattr(rows, "dtype", None), "names", None) is not None:
        import numpy as np

        try:
            times = rows["time_msc"]
        except (KeyError, TypeError, ValueError) as exc:
            raise TickAttestationError("CopyTicksRange row is incomplete") from exc
        if np.any(times < start_msc) or np.any(times > end_msc):
            raise TickAttestationError("CopyTicksRange returned a row outside requested range")
        evidence = _canonical_numpy_tick_stream(rows)
        ticks = (TickRecord(**{name: row[name].item() if hasattr(row[name], "item")
                               else row[name] for name in _TICK_SOURCE_FIELDS}) for row in rows)
        return _attach_tick_segments(
            evidence, ticks, symbol, timeframe, start_utc, end_utc)
    names = tuple(TickRecord.__dataclass_fields__)

    def read(row: object, name: str) -> Any:
        return row[name]  # type: ignore[index]

    try:
        ticks = tuple(TickRecord(**{name: read(row, name) for name in names}) for row in rows)
        if any(tick.time_msc < start_msc or tick.time_msc > end_msc for tick in ticks):
            raise TickAttestationError("CopyTicksRange returned a row outside requested range")
        return _attach_tick_segments(
            canonical_tick_stream(ticks), ticks, symbol, timeframe, start_utc, end_utc)
    except (KeyError, AttributeError, TypeError) as exc:
        raise TickAttestationError("CopyTicksRange row is incomplete") from exc


def _attach_tick_segments(
    evidence: TickStreamEvidence, ticks: Iterable[TickRecord], symbol: str,
    timeframe: str | None, start: datetime, end: datetime,
) -> TickStreamEvidence:
    if timeframe is None:
        return evidence
    from rtb.tester.tick_divergence import build_tick_segment_evidence
    segments = build_tick_segment_evidence(
        ticks, symbol=symbol, timeframe=timeframe, start_utc=start, end_utc=end)
    return TickStreamEvidence(
        evidence.payload,
        evidence.count,
        evidence.digest,
        segments.canonical_json(),
        evidence.daily_bid_extrema,
    )


def provider_inclusive_tick_bounds(
    start_utc: datetime, end_utc: datetime
) -> tuple[datetime, datetime]:
    """Translate an exact millisecond ``[start,end)`` window for MT5's inclusive API."""
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise TickAttestationError("CopyTicksRange bounds must be ordered aware instants")
    start = start_utc.astimezone(UTC)
    end = end_utc.astimezone(UTC)
    if start.microsecond % 1000 or end.microsecond % 1000 or start >= end:
        raise TickAttestationError(
            "CopyTicksRange bounds must be ordered millisecond-precision instants"
        )
    return start, end - timedelta(milliseconds=1)


def _epoch_milliseconds(value: datetime) -> int:
    delta = value - datetime(1970, 1, 1, tzinfo=UTC)
    return delta.days * 86_400_000 + delta.seconds * 1000 + delta.microseconds // 1000


def _canonical_numpy_tick_dtype(np: Any) -> Any:
    return np.dtype([("kind", "u1"), *((name, dtype) for name, _fmt, dtype in _CANONICAL_TICK_SCHEMA)])  # noqa: E501


def _canonical_numpy_tick_stream(rows: Any) -> TickStreamEvidence:
    """Hash MT5's structured ndarray in bounded vectorized chunks."""
    import numpy as np

    required = _TICK_SOURCE_FIELDS
    if not set(required) <= set(rows.dtype.names or ()) or rows.ndim != 1:
        raise TickAttestationError("CopyTicksRange row is incomplete")
    packed_dtype = _canonical_numpy_tick_dtype(np)
    digest = hashlib.sha256(_HEADER)
    extrema = _DailyBidExtremaAccumulator()
    retained: list[bytes] | None = [] if len(rows) * packed_dtype.itemsize <= 64 << 20 else None
    for offset in range(0, len(rows), 500_000):
        source = rows[offset : offset + 500_000]
        try:
            invalid = _first_invalid_numpy_tick(source, block_offset=offset)
            if invalid is not None:
                row_index, category = invalid
                raise TickAttestationError(
                    "CopyTicksRange contains invalid tick values "
                    f"(row_index={row_index}, field={category})"
                )
            packed = np.empty(len(source), dtype=packed_dtype)
            packed["kind"] = 1
            for name in CANONICAL_TICK_FIELDS:
                packed[name] = source[name]
            raw = packed.tobytes()
        except TickAttestationError:
            raise
        except (TypeError, ValueError, OverflowError) as exc:
            raise TickAttestationError("CopyTicksRange row is incomplete") from exc
        digest.update(raw)
        extrema.update_numpy(packed)
        if retained is not None:
            retained.append(raw)
    payload = _HEADER + b"".join(retained) if retained is not None else None
    return TickStreamEvidence(
        payload, len(rows), digest.hexdigest(), daily_bid_extrema=extrema.evidence()
    )


@dataclass(slots=True)
class CanonicalNumpyTickAccumulator:
    """OOM-bounded canonical accumulator for ordered raw MT5 ndarray chunks."""

    _digest: Any = field(default_factory=lambda: hashlib.sha256(_HEADER))
    _count: int = 0
    _last_time_msc: int | None = None
    _segments: Any = None
    _extrema: Any = field(default_factory=lambda: _DailyBidExtremaAccumulator())
    on_progress: Callable[[int], None] | None = None
    progress_block_size: int = 500_000
    _reported_count: int = 0

    def __post_init__(self) -> None:
        if self.progress_block_size <= 0:
            raise ValueError("progress block size must be positive")

    def _report_full_blocks(self) -> None:
        completed = self._count - self._count % self.progress_block_size
        if completed > self._reported_count and self.on_progress is not None:
            self.on_progress(completed)
            self._reported_count = completed

    def configure_segments(
        self, *, symbol: str, timeframe: str, start_utc: datetime, end_utc: datetime
    ) -> None:
        from rtb.tester.tick_divergence import CanonicalTickSegmentAccumulator
        self._segments = CanonicalTickSegmentAccumulator(
            symbol=symbol, timeframe=timeframe, start_utc=start_utc, end_utc=end_utc)

    def update(self, rows: Any, *, start_msc: int, end_msc: int) -> None:
        import numpy as np

        required = _TICK_SOURCE_FIELDS
        if getattr(getattr(rows, "dtype", None), "names", None) is None:
            prior_chunk_last = self._last_time_msc
            local_last: int | None = None
            try:
                for row in rows:
                    tick = TickRecord(**{name: row[name] for name in required})
                    time_msc = _integer(tick.time_msc, low=0, high=(1 << 63) - 1, field="time_msc")
                    if (
                        not start_msc <= time_msc <= end_msc
                        or (prior_chunk_last is not None and time_msc <= prior_chunk_last)
                        or (local_last is not None and time_msc < local_last)
                    ):
                        raise TickAttestationError(
                            "CopyTicksRange chunks are out of range or order"
                        )
                    encoded = canonical_tick_stream((tick,))
                    assert encoded.payload is not None
                    self._digest.update(encoded.payload[len(_HEADER) :])
                    self._extrema.update(tick)
                    if self._segments is not None:
                        self._segments.update(tick)
                    self._count += 1
                    if self._count % self.progress_block_size == 0:
                        self._report_full_blocks()
                    local_last = time_msc
                if local_last is not None:
                    self._last_time_msc = local_last
            except (KeyError, AttributeError, TypeError) as exc:
                raise TickAttestationError("CopyTicksRange row is incomplete") from exc
            return
        if not set(required) <= set(rows.dtype.names or ()) or rows.ndim != 1:
            raise TickAttestationError("CopyTicksRange row is incomplete")
        times = rows["time_msc"]
        for offset in range(0, len(rows), 500_000):
            source = rows[offset : offset + 500_000]
            try:
                invalid = _first_invalid_numpy_tick(source, block_offset=offset)
            except (TypeError, ValueError, OverflowError) as exc:
                raise TickAttestationError("CopyTicksRange row is incomplete") from exc
            if invalid is not None:
                row_index, category = invalid
                raise TickAttestationError(
                    "CopyTicksRange contains invalid tick values "
                    f"(row_index={row_index}, field={category})"
                )
        if len(rows) and (
            np.any(times < start_msc)
            or np.any(times > end_msc)
            or np.any(times[1:] < times[:-1])
            or (self._last_time_msc is not None and int(times[0]) <= self._last_time_msc)
        ):
            raise TickAttestationError("CopyTicksRange chunks are out of range or order")
        packed_dtype = _canonical_numpy_tick_dtype(np)
        offset = 0
        while offset < len(rows):
            remaining = self.progress_block_size - self._count % self.progress_block_size
            source = rows[offset : offset + remaining]
            try:
                packed = np.empty(len(source), dtype=packed_dtype)
                packed["kind"] = 1
                for name in CANONICAL_TICK_FIELDS:
                    packed[name] = source[name]
                self._digest.update(packed.tobytes())
            except (TypeError, ValueError, OverflowError) as exc:
                raise TickAttestationError("CopyTicksRange row is incomplete") from exc
            if self._segments is not None:
                self._segments.update_numpy(packed, source["time_msc"])
            self._extrema.update_numpy(packed)
            self._count += len(source)
            if self._count > (1 << 64) - 1:
                raise TickAttestationError("tick count exceeds uint64")
            self._report_full_blocks()
            offset += len(source)
        if len(rows):
            self._last_time_msc = int(times[-1])

    def evidence(self) -> TickStreamEvidence:
        if self._count > self._reported_count and self.on_progress is not None:
            self.on_progress(self._count)
            self._reported_count = self._count
        segments = None if self._segments is None else self._segments.finish().canonical_json()
        return TickStreamEvidence(
            None, self._count, self._digest.hexdigest(), segments, self._extrema.evidence()
        )


def _numpy_integer_domain_mask(
    source: Any, field: str, *, low: int, high: int,
) -> Any:
    """Identify rows that cannot satisfy the scalar integer encoder's domain."""
    import numpy as np

    values = source[field]
    if values.dtype.kind not in "iu":
        return np.ones(len(source), dtype=bool)
    below = values < low if low > 0 or values.dtype.kind == "i" else np.zeros(len(source), bool)
    return below | (values > high)


def _first_invalid_numpy_tick(source: Any, *, block_offset: int) -> tuple[int, str] | None:
    """Return the first invalid row and category without exposing market values."""
    import numpy as np

    integer_kinds = {
        name: source[name].dtype.kind in "iu"
        for name in ("time", "time_msc", "volume", "flags")
    }
    empty = np.zeros(len(source), dtype=bool)
    checks = (
        (
            "time:integer_domain",
            _numpy_integer_domain_mask(
                source, "time", low=-(1 << 63), high=(1 << 63) - 1
            ),
        ),
        ("time_msc:negative", source["time_msc"] < 0 if integer_kinds["time_msc"] else empty),
        (
            "time_msc:integer_domain",
            _numpy_integer_domain_mask(source, "time_msc", low=0, high=(1 << 63) - 1),
        ),
        (
            "volume:integer_domain",
            _numpy_integer_domain_mask(source, "volume", low=0, high=(1 << 64) - 1),
        ),
        (
            "flags:integer_domain",
            _numpy_integer_domain_mask(source, "flags", low=0, high=(1 << 32) - 1),
        ),
        (
            "time:incoherent",
            source["time"] != source["time_msc"] // 1000
            if integer_kinds["time"] and integer_kinds["time_msc"] else empty,
        ),
        (
            "flags:undefined_bits",
            np.bitwise_and(
                source["flags"], np.uint32(~_ALLOWED_TICK_FLAG_MASK & 0xFFFFFFFF)
            ) != 0 if integer_kinds["flags"] else empty,
        ),
        *(
            (f"{name}:nonfinite", ~np.isfinite(source[name]))
            for name in (
                "bid",
                "ask",
                "last",
                "volume_real",
            )
        ),
    )
    first: tuple[int, int, str] | None = None
    for priority, (category, mask) in enumerate(checks):
        indices = np.flatnonzero(mask)
        if indices.size:
            candidate = (int(indices[0]), priority, category)
            if first is None or candidate < first:
                first = candidate
    if first is None:
        return None
    return block_offset + first[0], first[2]


def copy_ticks_server_window_evidence(
    copy_ticks_range: object,
    *,
    symbol: str,
    start_local: str,
    end_local: str,
    server_timezone: str,
    selection_flags: int,
) -> TickStreamEvidence:
    """Read a pinned server-local window without guessing clock gaps or folds.

    MT5's Python API reads `copy_ticks_range` bounds and stamps ticks in
    broker-server wall time (the same domain as the Strategy Tester's server
    dates), so the validated local window reaches the provider unshifted, as
    the epoch of its wall time. The clock only refuses a local bound that is
    ambiguous or nonexistent across a DST change.
    """

    try:
        clock = BrokerClock.from_reference(server_timezone)
        start_wall = datetime.fromisoformat(start_local)
        end_wall = datetime.fromisoformat(end_local)
        if start_wall.tzinfo is not None or end_wall.tzinfo is not None:
            raise ValueError("server-local bounds must be naive wall times")
        broker_local_to_utc(start_wall, clock)
        broker_local_to_utc(end_wall, clock)
    except ValueError as exc:
        raise TickAttestationError("invalid IANA or typed broker server window") from exc

    return copy_ticks_range_evidence(
        copy_ticks_range,
        symbol=symbol,
        start_utc=start_wall.replace(tzinfo=UTC),
        end_utc=end_wall.replace(tzinfo=UTC),
        selection_flags=selection_flags,
    )


def _integer(value: object, *, low: int, high: int, field: str) -> int:
    if isinstance(value, bool):
        raise TickAttestationError(f"{field} is not an integer in range")
    try:
        result = operator.index(value)  # type: ignore[arg-type]
    except TypeError as exc:
        raise TickAttestationError(f"{field} is not an integer in range") from exc
    if not low <= result <= high:
        raise TickAttestationError(f"{field} is not an integer in range")
    return result


def _binary64(value: Any, *, field: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise TickAttestationError(f"{field} is not finite binary64") from exc
    if not math.isfinite(result):
        raise TickAttestationError(f"{field} is not finite binary64")
    return result


def canonical_tick_record_and_field_bytes(tick: TickRecord) -> tuple[bytes, dict[str, bytes]]:
    """Validate once and encode one record plus each named schema-v1 field."""
    time = _integer(tick.time, low=-(1 << 63), high=(1 << 63) - 1, field="time")
    time_msc = _integer(tick.time_msc, low=0, high=(1 << 63) - 1, field="time_msc")
    if time != time_msc // 1000:
        raise TickAttestationError("time and time_msc are incoherent")
    volume = _integer(tick.volume, low=0, high=(1 << 64) - 1, field="volume")
    flags = _integer(tick.flags, low=0, high=(1 << 32) - 1, field="flags")
    if flags & ~_ALLOWED_TICK_FLAG_MASK:
        raise TickAttestationError("flags contain undefined ENUM_TICK_FLAGS bits")
    values = {
        "time": time, "time_msc": time_msc,
        "bid": _binary64(tick.bid, field="bid"), "ask": _binary64(tick.ask, field="ask"),
        "last": _binary64(tick.last, field="last"), "volume": volume,
        "volume_real": _binary64(tick.volume_real, field="volume_real"), "flags": flags,
    }
    fields = {
        name: struct.pack(fmt, values[name]) for name, fmt, _numpy in _CANONICAL_TICK_SCHEMA
    }
    return b"\x01" + b"".join(fields.values()), fields


def canonical_tick_field_bytes(tick: TickRecord) -> dict[str, bytes]:
    return canonical_tick_record_and_field_bytes(tick)[1]


def canonical_tick_record_bytes(tick: TickRecord) -> bytes:
    return canonical_tick_record_and_field_bytes(tick)[0]


class _DailyBidExtremaAccumulator:
    """Bounded day envelopes while canonical stream bytes remain the sole payload."""

    def __init__(self, *, maximum_days: int = 2048) -> None:
        self.maximum_days = maximum_days
        self._values: dict[str, tuple[float, float]] = {}

    def update(self, tick: TickRecord) -> None:
        _record, fields = canonical_tick_record_and_field_bytes(tick)
        instant = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(
            milliseconds=int.from_bytes(fields["time_msc"], signed=True)
        )
        day, bid = instant.date().isoformat(), _binary64(tick.bid, field="bid")
        prior = self._values.get(day)
        if prior is None:
            if len(self._values) >= self.maximum_days:
                raise TickAttestationError("daily tick extrema bound would be exceeded")
            ask = _binary64(tick.ask, field="ask")
            self._values[day] = (bid, bid, ask, ask)
        else:
            ask = _binary64(tick.ask, field="ask")
            self._values[day] = (
                min(prior[0], bid), max(prior[1], bid), min(prior[2], ask), max(prior[3], ask)
            )

    def update_numpy(self, packed: Any) -> None:
        """Merge contiguous UTC-day runs without per-tick Python conversion."""
        import numpy as np

        if not len(packed):
            return
        day_numbers = packed["time_msc"] // 86_400_000
        starts = np.r_[0, np.flatnonzero(day_numbers[1:] != day_numbers[:-1]) + 1]
        stops = np.r_[starts[1:], len(packed)]
        epoch = datetime(1970, 1, 1, tzinfo=UTC)
        for start, stop in zip(starts, stops, strict=True):
            day = (epoch + timedelta(days=int(day_numbers[start]))).date().isoformat()
            bids, asks = packed["bid"][start:stop], packed["ask"][start:stop]
            values = (
                float(bids[np.argmin(bids)]), float(bids[np.argmax(bids)]),
                float(asks[np.argmin(asks)]), float(asks[np.argmax(asks)]),
            )
            prior = self._values.get(day)
            if prior is None:
                if len(self._values) >= self.maximum_days:
                    raise TickAttestationError("daily tick extrema bound would be exceeded")
                self._values[day] = values
            else:
                self._values[day] = (
                    min(prior[0], values[0]), max(prior[1], values[1]),
                    min(prior[2], values[2]), max(prior[3], values[3]),
                )

    def evidence(self) -> tuple[DailyBidExtrema, ...]:
        return tuple(DailyBidExtrema(day, *values) for day, values in sorted(self._values.items()))


def _validate_daily_bid_extrema(values: tuple[DailyBidExtrema, ...]) -> None:
    prior = ""
    for value in values:
        if (
            not isinstance(value, DailyBidExtrema)
            or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.day)
            or any(
                isinstance(item, bool)
                or not isinstance(item, (int, float))
                or not math.isfinite(item)
                for item in (value.bid_min, value.bid_max, value.ask_min, value.ask_max)
            )
            or value.bid_min > value.bid_max
            or value.ask_min > value.ask_max
            or value.day <= prior
        ):
            raise TickAttestationError("daily tick extrema evidence is malformed")
        prior = value.day


def _market_divergence_evidence(
    *, owned_count: int, owned_digest: str, owned_extrema: object, independent: TickStreamEvidence,
    owned_segments_json: str | None = None, localization: dict[str, object] | None = None,
) -> MarketDivergenceEvidence:
    """Construct the narrow deferable divergence only from complete daily envelopes."""
    if not isinstance(owned_extrema, list):
        raise TickAttestationError("owned daily tick extrema are absent")
    try:
        if any(not isinstance(item, dict) or set(item) != {
            "day", "bid_min", "bid_max", "ask_min", "ask_max"
        } for item in owned_extrema):
            raise TypeError
        source_daily = tuple(DailyBidExtrema(**item) for item in owned_extrema)
    except (TypeError, ValueError) as exc:
        raise TickAttestationError("owned daily tick extrema are malformed") from exc
    _validate_daily_bid_extrema(source_daily)
    _validate_daily_bid_extrema(independent.daily_bid_extrema)
    if not source_daily or tuple(item.day for item in source_daily) != tuple(
        item.day for item in independent.daily_bid_extrema
    ):
        raise TickAttestationError("daily tick extrema are incomplete")
    from rtb.tester.tick_divergence import DailyReachability
    reachability = tuple(
        DailyReachability(
            left.day, left.bid_min, left.bid_max, right.bid_min, right.bid_max,
            left.ask_min, left.ask_max, right.ask_min, right.ask_max,
        )
        for left, right in zip(source_daily, independent.daily_bid_extrema, strict=True)
    )
    return MarketDivergenceEvidence(
        TickStreamEvidence(
            None, owned_count, owned_digest, owned_segments_json, source_daily),
        TickStreamEvidence(
            None, independent.count, independent.digest, independent.segment_evidence_json,
            daily_bid_extrema=independent.daily_bid_extrema,
        ),
        reachability,
        **({"localization": localization} if localization is not None else {}),
    )


def canonical_tick_stream(ticks: Iterable[TickRecord]) -> TickStreamEvidence:
    """Encode canonical ticks and bounded UTC-day bid extrema without deduplication."""
    payload = bytearray(_HEADER)
    extrema = _DailyBidExtremaAccumulator()
    count = 0
    for tick in ticks:
        payload.extend(canonical_tick_record_and_field_bytes(tick)[0])
        extrema.update(tick)
        count += 1
        if count > (1 << 64) - 1:
            raise TickAttestationError("tick count exceeds uint64")
    exact = bytes(payload)
    return TickStreamEvidence(
        exact, count, hashlib.sha256(exact).hexdigest(), daily_bid_extrema=extrema.evidence()
    )


@dataclass(frozen=True, slots=True)
class CanonicalAttestationFrame:
    """One parsed, canonical transport frame for every attestation consumer."""

    payload: Mapping[str, object]
    line: str


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    payload: dict[str, object] = {}
    for key, value in pairs:
        if key in payload:
            raise TickAttestationError("attestation frame contains duplicate keys")
        payload[key] = value
    return payload


def _reject_nonfinite(value: str) -> None:
    raise TickAttestationError(f"attestation frame contains non-finite number {value}")


def canonical_attestation_frame(line: str) -> CanonicalAttestationFrame:
    """Parse finite JSON once and normalize it before any attestation authority check."""
    if not line.startswith(_PREFIX):
        raise TickAttestationError("attestation frame prefix is missing")
    try:
        payload = json.loads(
            line[len(_PREFIX) :],
            object_pairs_hook=_unique_object,
            parse_constant=_reject_nonfinite,
        )
        canonical = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except TickAttestationError:
        raise
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise TickAttestationError("attestation frame is malformed") from exc
    if not isinstance(payload, dict):
        raise TickAttestationError("attestation frame is not an object")
    return CanonicalAttestationFrame(payload, _PREFIX + canonical)


def _canonical_payload(line: str) -> Mapping[str, object]:
    return canonical_attestation_frame(line).payload


def _require_logical_v2_structure(
    start: CanonicalAttestationFrame, end: CanonicalAttestationFrame,
    *, attempt_id: str, reservation_sha256: str,
) -> None:
    """Reject END-shaped stumps before they can satisfy readiness."""
    common = {
        "attempt_id": attempt_id,
        "domain": _DOMAIN,
        "reservation_sha256": reservation_sha256,
        "schema_version": _ATTESTATION_SCHEMA_VERSION,
    }
    if (
        any(start.payload.get(key) != value for key, value in common.items())
        or start.payload.get("event") != "START"
    ):
        raise TickAttestationError("owned START structural schema differs")
    if (
        any(end.payload.get(key) != value for key, value in common.items())
        or end.payload.get("event") != "END"
    ):
        raise TickAttestationError("owned END structural schema differs")


def reconstruct_owned_attestation(
    appended: bytes, *, attempt_id: str, reservation_sha256: str,
) -> tuple[str, str]:
    """Rebuild the one admissible logical-v2 START/END pair from owned journal bytes."""
    try:
        frames = tuple(
            canonical_attestation_frame(frame)
            for frame in extract_attestation_frames(decode_owned_journal(appended).splitlines())
        )
    except TickAttestationError:
        raise
    except ValueError as exc:
        raise TickAttestationError("owned attestation frames are malformed") from exc
    matching = tuple(
        frame for frame in frames
        if (frame.payload.get("attempt_id"), frame.payload.get("reservation_sha256"))
        == (attempt_id, reservation_sha256)
    )
    starts = tuple(frame for frame in matching if frame.payload.get("event") == "START")
    ends = tuple(frame for frame in matching if frame.payload.get("event") == "END")
    chunks = tuple(frame for frame in matching if frame.payload.get("event") == "DAILY_EXTREMA")
    if len(starts) != 1 or len(ends) != 1 or len(matching) != 2 + len(chunks):
        raise TickAttestationError("owned attestation requires exactly one START and END")
    start, end = starts[0], ends[0]
    if start.payload.get("schema_version") != _ATTESTATION_SCHEMA_VERSION:
        raise TickAttestationError("owned START schema differs")
    if not chunks:
        if end.payload.get("schema_version") != _ATTESTATION_SCHEMA_VERSION:
            raise TickAttestationError("owned END schema differs")
        _require_logical_v2_structure(
            start, end, attempt_id=attempt_id, reservation_sha256=reservation_sha256,
        )
        return start.line, end.line
    transport_end_keys = {
        "attempt_id", "count", "digest", "domain", "event", "observations",
        "reservation_sha256", "schema_version", "daily_extrema_count",
    }
    if (
        set(end.payload) != transport_end_keys
        or end.payload.get("schema_version") != 3
        or type(end.payload.get("daily_extrema_count")) is not int
        or end.payload["daily_extrema_count"] != len(chunks)
    ):
        raise TickAttestationError("transport END differs")
    extrema: list[dict[str, object]] = []
    prior_day = ""
    for index, chunk in enumerate(chunks):
        value = chunk.payload
        if (
            set(value) != {
                "attempt_id", "reservation_sha256", "event", "schema_version", "index", "day",
                "bid_min", "bid_max", "ask_min", "ask_max",
            }
            or value.get("schema_version") != 3
            or type(value.get("index")) is not int
            or value["index"] != index
        ):
            raise TickAttestationError("transport extrema indices differ")
        day = value.get("day")
        try:
            valid_day = isinstance(day, str) and datetime.strptime(
                day, "%Y-%m-%d"
            ).strftime("%Y-%m-%d") == day
        except ValueError:
            valid_day = False
        if not valid_day or day <= prior_day:
            raise TickAttestationError("transport extrema days differ")
        prior_day = day
        item: dict[str, object] = {"day": day}
        for name in ("bid_min", "bid_max", "ask_min", "ask_max"):
            bits = value.get(name)
            if not isinstance(bits, str) or not re.fullmatch(r"[0-9a-f]{16}", bits):
                raise TickAttestationError("transport extrema bits differ")
            number = struct.unpack(">d", bytes.fromhex(bits))[0]
            if not math.isfinite(number):
                raise TickAttestationError("transport extrema is non-finite")
            item[name] = number
        if item["bid_min"] > item["bid_max"] or item["ask_min"] > item["ask_max"]:
            raise TickAttestationError("transport extrema bounds differ")
        extrema.append(item)
    logical = dict(end.payload)
    logical.pop("daily_extrema_count")
    logical["schema_version"] = _ATTESTATION_SCHEMA_VERSION
    logical["daily_bid_extrema"] = extrema
    logical_frame = canonical_attestation_frame(
        _PREFIX + json.dumps(logical, sort_keys=True, separators=(",", ":"), allow_nan=False)
    )
    _require_logical_v2_structure(
        start, logical_frame, attempt_id=attempt_id, reservation_sha256=reservation_sha256,
    )
    return start.line, logical_frame.line


def journal_attestation_ready(appended: bytes, *, attempt_id: str, reservation_sha256: str) -> bool:
    """Fail closed unless the owned bytes reconstruct to one logical-v2 pair."""
    try:
        reconstruct_owned_attestation(
            appended, attempt_id=attempt_id, reservation_sha256=reservation_sha256,
        )
    except TickAttestationError:
        return False
    return True


def verify_attestation_frames(
    frames: Iterable[str],
    *,
    attempt_id: str,
    reservation_sha256: str,
    expected_ticks: Iterable[TickRecord] | None = None,
    expected_stream: IndependentTickEvidenceReader | None = None,
    expected_inputs: EffectiveRunInputs | None = None,
    expected_actual: Mapping[str, object],
    requested_model: int,
    expected_observations: Iterable[DependencyObservation],
) -> TickStreamEvidence:
    """Require one ordered canonical START/END pair and exact Python stream proof."""
    values = tuple(frames)
    if len(values) != 2:
        raise TickAttestationError("exactly one START and one END frame are required")
    start, end = map(_canonical_payload, values)
    common = {
        "attempt_id": attempt_id,
        "domain": _DOMAIN,
        "reservation_sha256": reservation_sha256,
        "schema_version": _ATTESTATION_SCHEMA_VERSION,
    }
    if set(start) != {*common, "event", "actual"} or start.get("event") != "START":
        raise TickAttestationError("START frame shape is invalid")
    if not isinstance(start.get("actual"), dict) or not start["actual"]:
        raise TickAttestationError("START actual runtime facts are missing")
    if requested_model != 4:
        raise TickAttestationError("decisive attestation requires requested Model 4")
    if start["actual"] != dict(expected_actual):
        raise TickAttestationError("START observed runtime facts differ")
    if (
        set(end) != {*common, "event", "count", "digest", "daily_bid_extrema", "observations"}
        or end.get("event") != "END"
    ):
        raise TickAttestationError("END frame shape is invalid")
    if end["observations"] != [item.canonical_payload() for item in expected_observations]:
        raise TickAttestationError("END dependency observations differ")
    if any(start.get(key) != value or end.get(key) != value for key, value in common.items()):
        raise TickAttestationError("attestation identity was substituted")
    count = _integer(end["count"], low=0, high=(1 << 64) - 1, field="count")
    digest = end["digest"]
    if not isinstance(digest, str) or len(digest) != 64 or set(digest) - _DIGEST:
        raise TickAttestationError("END digest is malformed")
    if (expected_ticks is None) == (expected_stream is None):
        raise TickAttestationError("exactly one raw tick source or independent reader is required")
    if expected_stream is not None:
        from rtb.tester.receipt import EffectiveRunInputs

        if (not isinstance(expected_stream, IndependentTickEvidenceReader)
                or not isinstance(expected_inputs, EffectiveRunInputs)):
            raise TickAttestationError("independent reader requires typed scoped run inputs")
        expected_inputs.require_canonical()
        actual = start["actual"]
        assert isinstance(actual, dict)
        if actual.get("period") != _MT5_PERIOD_CODES.get(expected_inputs.period):
            raise TickAttestationError("START period differs from independent stream scope")
        symbol = actual.get("symbol")
        if not isinstance(symbol, str) or not symbol:
            raise TickAttestationError("START symbol is missing")
        expected = copy_ticks_range_evidence(
            expected_stream, symbol=symbol,
            start_utc=datetime.fromisoformat(
                expected_inputs.window_from_utc.replace("Z", "+00:00")),
            end_utc=datetime.fromisoformat(expected_inputs.window_to_utc.replace("Z", "+00:00")),
            selection_flags=-1, timeframe=expected_inputs.period,
        )
        if end["daily_bid_extrema"] != [
            {"day": item.day, "bid_min": item.bid_min, "bid_max": item.bid_max,
             "ask_min": item.ask_min, "ask_max": item.ask_max}
            for item in expected.daily_bid_extrema
        ]:
            raise TickAttestationError("delivered daily tick extrema differ")
    else:
        assert expected_ticks is not None
        expected = canonical_tick_stream(expected_ticks)
    if (count, digest) != (expected.count, expected.digest):
        raise TickAttestationError("delivered tick count or digest differs")
    return expected
