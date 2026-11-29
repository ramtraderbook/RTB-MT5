#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110701;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int InpBoxStartMinute = 570;
input int InpBoxEndMinute = 580;
input int InpEntryEndMinute = 720;
input int InpBrokerStandardOffset = 120;
input int InpBrokerDaylightOffset = 180;
input double InpWickBodyRatio = 2.0;

SStrategyContext g_ctx;
int g_day = 0;
bool g_preopen = false;
bool g_box_seen = false;
bool g_spent = false;
bool g_uncertain = false;
double g_low = 0.0;
double g_high = 0.0;
datetime g_last_tick = 0;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0 || !MathIsValidNumber(InpRiskPerTrade)
      || InpBoxStartMinute < 0 || InpBoxStartMinute >= InpBoxEndMinute || InpBoxEndMinute >= InpEntryEndMinute || InpEntryEndMinute > 1440
      || InpBrokerStandardOffset < -720 || InpBrokerStandardOffset > 840 || InpBrokerDaylightOffset < -720 || InpBrokerDaylightOffset > 840
      || !MathIsValidNumber(InpWickBodyRatio) || InpWickBodyRatio <= 0.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
  }

void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || tick.time < g_last_tick || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
     { g_uncertain = true; return; }
   g_last_tick = tick.time;
   MqlDateTime server;
   if(!TimeToStruct(tick.time, server)) { g_uncertain = true; return; }
   // Refuse the entire US DST transition day: offsets are ambiguous there.
   int sunday = server.day - server.day_of_week;
   if(server.day_of_week == 0 && ((server.mon == 3 && sunday >= 8 && sunday <= 14) || (server.mon == 11 && sunday >= 1 && sunday <= 7)))
     { g_uncertain = true; return; }
   bool dst = (server.mon > 3 && server.mon < 11) || (server.mon == 3 && sunday >= 8) || (server.mon == 11 && sunday < 1);
   int offset = dst ? InpBrokerDaylightOffset : InpBrokerStandardOffset;
   datetime ny_time = tick.time - offset * 60 - (dst ? 4 : 5) * 3600;
   MqlDateTime ny;
   if(!TimeToStruct(ny_time, ny)) { g_uncertain = true; return; }
   int day = ny.year * 10000 + ny.mon * 100 + ny.day;
   int minute = ny.hour * 60 + ny.min;
   if(day != g_day)
     {
      g_day = day; g_preopen = false; g_box_seen = false; g_spent = false; g_uncertain = false;
      g_low = 0.0; g_high = 0.0;
     }
   if(minute < InpBoxStartMinute) g_preopen = true;
   if(g_preopen && minute >= InpBoxStartMinute && minute < InpBoxEndMinute)
     {
      if(!g_box_seen) { g_low = tick.bid; g_high = tick.bid; g_box_seen = true; }
      else { g_low = MathMin(g_low, tick.bid); g_high = MathMax(g_high, tick.bid); }
     }
   if(!Context_IsNewBar(g_ctx)) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 2, bars) != 2) return;
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) { g_uncertain = true; return; }
   if(!g_preopen || !g_box_seen || g_uncertain || g_spent || own != 0 || pending != 0 || minute >= InpEntryEndMinute || minute < InpBoxEndMinute || g_high <= g_low) return;
   datetime bar_ny = bars[0].time - offset * 60 - (dst ? 4 : 5) * 3600;
   MqlDateTime bn;
   if(!TimeToStruct(bar_ny, bn) || bn.year != ny.year || bn.mon != ny.mon || bn.day != ny.day || bn.hour * 60 + bn.min < InpBoxEndMinute) return;
   double body = bars[0].close - bars[0].open;
   double prior = bars[1].close - bars[1].open;
   double size = body >= 0.0 ? body : -body;
   double upper = bars[0].high - MathMax(bars[0].open, bars[0].close);
   double lower = MathMin(bars[0].open, bars[0].close) - bars[0].low;
   bool inside = bars[0].close > g_low && bars[0].close < g_high;
   bool below = bars[0].low < g_low;
   bool above = bars[0].high > g_high;
   bool long_setup = below && inside && body > 0.0 && ((lower >= InpWickBodyRatio * size && upper <= size) || (prior < 0.0 && bars[0].open <= bars[1].close && bars[0].close >= bars[1].open));
   bool short_setup = above && inside && body < 0.0 && ((upper >= InpWickBodyRatio * size && lower <= size) || (prior > 0.0 && bars[0].open >= bars[1].close && bars[0].close <= bars[1].open));
   double step = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(step) || step <= 0.0 || _Point <= 0.0) return;
   double sl = long_setup ? bars[0].low - step : bars[0].high + step;
   double tp = long_setup ? g_high : g_low;
   bool eligible = (long_setup && sl < tick.ask && tp > tick.ask) || (short_setup && sl > tick.bid && tp < tick.bid);
   double distance = long_setup ? tick.ask - sl : sl - tick.bid;
   double lot = eligible ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, distance / _Point) : 0.0;
   bool risk_ok = lot > 0.0;
   string signal = long_setup && eligible && risk_ok ? "long" : (short_setup && eligible && risk_ok ? "short" : "none");
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;long_setup=%d;short_setup=%d;eligible=%d;risk_ok=%d;below_box=%d;inside_box=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, long_setup ? 1 : 0, short_setup ? 1 : 0, eligible ? 1 : 0, risk_ok ? 1 : 0, below ? 1 : 0, inside ? 1 : 0));
   if(signal == "long")
     { g_spent = true; if(!Trade_OpenLong(g_ctx, lot, sl, tp)) g_uncertain = true; }
   else if(signal == "short")
     { g_spent = true; if(!Trade_OpenShort(g_ctx, lot, sl, tp)) g_uncertain = true; }
  }
