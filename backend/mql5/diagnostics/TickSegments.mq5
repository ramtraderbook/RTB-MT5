// BEGIN DIAGNOSTIC LIFECYCLE
// Appended to the canonical segment implementation; no trade operations.
bool g_diagnostic_started=false;
int OnInit()
  {
   g_rtb_invalid=false;
   if(!RTBSHA256SelfTest()) return INIT_FAILED;
   RTBSHA256Init();
   if(!RTBSegmentInit()) return INIT_FAILED;
   g_diagnostic_started=true;
   return INIT_SUCCEEDED;
  }
void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol,tick)) { g_rtb_invalid=true; return; }
   if(tick.time_msc<InpAttestationWindowStartMsc ||
      tick.time_msc>=InpAttestationWindowEndMsc) return;
   if(!RTBSegmentTick(tick)) g_rtb_invalid=true;
  }
void OnDeinit(const int reason)
  {
   if(g_diagnostic_started && !g_rtb_invalid) RTBSegmentFinish();
  }
