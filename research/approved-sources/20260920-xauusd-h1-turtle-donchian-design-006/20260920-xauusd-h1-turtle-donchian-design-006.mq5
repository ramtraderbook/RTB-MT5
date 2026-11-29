// RTB_GENERATION_INPUT_SHA256=7846d6907ccddac38e0c044028bd549033aa671e7fc5f240e009abd22b60522e
#define RTB_ALLOWED_TICK_FLAG_MASK 0x4FE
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
string RTBInputJson() { return "{"+"\"InpAtrPeriod\":"+IntegerToString(InpAtrPeriod)+","+"\"InpEntryChannelBars\":"+IntegerToString(InpEntryChannelBars)+","+"\"InpExitChannelBars\":"+IntegerToString(InpExitChannelBars)+","+"\"InpSmaPeriod\":"+IntegerToString(InpSmaPeriod)+","+"\"InpStopAtrMultiple\":"+DoubleToString(InpStopAtrMultiple,17)+"}"; }
 bool RTBObserveDependencies(){bool ready=true;  return ready;}  bool RTBObservationsReady(){return true;} string RTBObservationJson(){return "["+""+"]";}
bool RTBSHA256SelfTest(){RTBState saved;RTBSave(saved);string hex="";bool ok=true;
 string vectors[5]={"abc","aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"};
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

//+------------------------------------------------------------------+
//| XAUUSD H1 Turtle Donchian long-only pilot Expert.                |
//+------------------------------------------------------------------+
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long   InpMagicNumber    = 20260920006;
input int    InpMaxPositions   = 1;
input double InpRiskPerTrade   = 50.0;
input double InpFixedLot       = 0.0;
input bool   InpDiagnosticMode = false;

input int    InpEntryChannelBars = 20;
input int    InpExitChannelBars  = 20;
input int    InpSmaPeriod        = 200;
input int    InpAtrPeriod        = 20;
input double InpStopAtrMultiple  = 2.0;

const double DesignMinLot = 0.01;
const double DesignMaxLot = 100.0;

SStrategyContext g_ctx;

void LogSignalEval(const datetime bar_time, const string signal, const int had_owned_count,
                   const int own_count, const double lot, const bool exited,
                   const bool entry_breakout, const bool trend_above_sma,
                   const bool exit_breakdown)
  {
   Signal_Log(g_ctx, "SIGNAL_EVAL",
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;"
                           "lot=%.8f;exit=%d;had_owned_long=%.1f;has_owned_long=%.1f;"
                           "entry_breakout=%.1f;trend_above_sma=%.1f;exit_breakdown=%.1f",
                           TimeToString(bar_time, TIME_DATE | TIME_MINUTES), signal,
                           own_count, InpMaxPositions, lot, exited ? 1 : 0,
                           had_owned_count > 0 ? 1.0 : 0.0, own_count > 0 ? 1.0 : 0.0,
                           entry_breakout ? 1.0 : 0.0, trend_above_sma ? 1.0 : 0.0,
                           exit_breakdown ? 1.0 : 0.0));
  }

bool CompletedSma(double &sma)
  {
   sma = 0.0;
   for(int shift = 1; shift <= InpSmaPeriod; shift++)
     {
      const double close_price = iClose(_Symbol, PERIOD_H1, shift);
      if(!MathIsValidNumber(close_price) || close_price <= 0.0)
         return false;
      sma += close_price;
     }
   sma /= InpSmaPeriod;
   return MathIsValidNumber(sma) && sma > 0.0;
  }

bool CompletedAtr(double &atr)
  {
   atr = 0.0;
   for(int shift = 1; shift <= InpAtrPeriod; shift++)
     {
      const double high_price = iHigh(_Symbol, PERIOD_H1, shift);
      const double low_price = iLow(_Symbol, PERIOD_H1, shift);
      const double previous_close = iClose(_Symbol, PERIOD_H1, shift + 1);
      if(!MathIsValidNumber(high_price) || !MathIsValidNumber(low_price)
         || !MathIsValidNumber(previous_close) || high_price <= 0.0
         || low_price <= 0.0 || previous_close <= 0.0 || high_price < low_price)
         return false;
      const double true_range = MathMax(high_price - low_price,
                                MathMax(MathAbs(high_price - previous_close),
                                        MathAbs(low_price - previous_close)));
      if(!MathIsValidNumber(true_range) || true_range <= 0.0)
         return false;
      atr += true_range;
     }
   atr /= InpAtrPeriod;
   return MathIsValidNumber(atr) && atr > 0.0;
  }

bool PriorChannels(double &prior_high, double &prior_low)
  {
   prior_high = 0.0;
   prior_low = 0.0;
   const int widest_channel = MathMax(InpEntryChannelBars, InpExitChannelBars);
   for(int shift = 2; shift <= widest_channel + 1; shift++)
     {
      const double high_price = iHigh(_Symbol, PERIOD_H1, shift);
      const double low_price = iLow(_Symbol, PERIOD_H1, shift);
      if(!MathIsValidNumber(high_price) || !MathIsValidNumber(low_price)
         || high_price <= 0.0 || low_price <= 0.0 || high_price < low_price)
         return false;
      if(shift <= InpEntryChannelBars + 1
         && (prior_high == 0.0 || high_price > prior_high))
         prior_high = high_price;
      if(shift <= InpExitChannelBars + 1
         && (prior_low == 0.0 || low_price < prior_low))
         prior_low = low_price;
     }
   return prior_high > 0.0 && prior_low > 0.0;
  }

int RTBUserOnInit()
  {
   if(InpEntryChannelBars <= 0 || InpExitChannelBars <= 0 || InpSmaPeriod <= 0
      || InpAtrPeriod <= 0 || !MathIsValidNumber(InpStopAtrMultiple)
      || InpStopAtrMultiple <= 0.0 || !MathIsValidNumber(InpRiskPerTrade)
      || InpRiskPerTrade <= 0.0)
      return INIT_FAILED;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_H1, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void RTBUserOnDeinit(const int reason)
  {
  }

void RTBUserOnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;

   const datetime bar_time = iTime(_Symbol, PERIOD_H1, 1);
   const int own_count = Ownership_CountOwn(g_ctx);
   const double signal_close = iClose(_Symbol, PERIOD_H1, 1);
   if(bar_time == 0 || !MathIsValidNumber(signal_close) || signal_close <= 0.0)
     {
      LogSignalEval(bar_time, "none", own_count, own_count, 0.0, false, false, false, false);
      return;
     }

   double prior_high = 0.0;
   double prior_low = 0.0;
   double sma = 0.0;
   if(!PriorChannels(prior_high, prior_low) || !CompletedSma(sma))
     {
      LogSignalEval(bar_time, "none", own_count, own_count, 0.0, false, false, false, false);
      return;
     }

   const bool entry_breakout = signal_close > prior_high;
   const bool trend_above_sma = signal_close > sma;
   const bool exit_breakdown = signal_close < prior_low;

   // Exit is terminal for this evaluated bar: never re-enter after an exit attempt.
   if(own_count > 0 && exit_breakdown)
     {
      const int close_result = Trade_CloseAllOwn(g_ctx);
      const int own_after_close = Ownership_CountOwn(g_ctx);
      const bool exited = close_result > 0 && own_after_close == 0;
      LogSignalEval(bar_time, "none", own_count, own_after_close, 0.0, exited,
                    entry_breakout, trend_above_sma, exit_breakdown);
      return;
     }

   if(own_count != 0 || !entry_breakout || !trend_above_sma)
     {
      LogSignalEval(bar_time, "none", own_count, own_count, 0.0, false,
                    entry_breakout, trend_above_sma, exit_breakdown);
      return;
     }

   double atr = 0.0;
   if(!CompletedAtr(atr))
     {
      LogSignalEval(bar_time, "none", own_count, own_count, 0.0, false,
                    entry_breakout, trend_above_sma, exit_breakdown);
      return;
     }

   const double stop_loss = signal_close - InpStopAtrMultiple * atr;
   MqlTick quote;
   const double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(!MathIsValidNumber(stop_loss) || stop_loss <= 0.0 || !SymbolInfoTick(_Symbol, quote)
      || !MathIsValidNumber(quote.ask) || quote.ask <= 0.0
      || !MathIsValidNumber(point) || point <= 0.0 || quote.ask <= stop_loss)
     {
      LogSignalEval(bar_time, "none", own_count, own_count, 0.0, false,
                    entry_breakout, trend_above_sma, exit_breakdown);
      return;
     }

   const double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade,
                                           (quote.ask - stop_loss) / point,
                                           DesignMinLot, DesignMaxLot);
   if(!MathIsValidNumber(lot) || lot <= 0.0)
     {
      LogSignalEval(bar_time, "none", own_count, own_count, 0.0, false,
                    entry_breakout, trend_above_sma, exit_breakdown);
      return;
     }

   const bool opened = Trade_OpenLong(g_ctx, lot, stop_loss, 0.0);
   const int own_after_open = Ownership_CountOwn(g_ctx);
   const bool entry_confirmed = opened && own_after_open == own_count + 1;
   LogSignalEval(bar_time, entry_confirmed ? "long" : "none", own_count, own_after_open,
                 entry_confirmed ? lot : 0.0, false,
                 entry_breakout, trend_above_sma, exit_breakdown);
   if(!entry_confirmed)
      return;
  }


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
