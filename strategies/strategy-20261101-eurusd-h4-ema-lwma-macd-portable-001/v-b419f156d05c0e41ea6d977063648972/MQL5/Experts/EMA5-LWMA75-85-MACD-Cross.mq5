// ema-lwma-macd revision 2: chart-relative validation; trading rules unchanged.
// Dependencies resolve to each RUN's explicit timeframe before verification;
// every target RUN still requires its own native qualification.
// RTB_DEPENDENCY macd_main PERIOD_CURRENT g_macd_handle 0 1 64
// RTB_DEPENDENCY macd_main_prev PERIOD_CURRENT g_macd_handle 0 2 64
// RTB_DEPENDENCY ema_close PERIOD_CURRENT g_ema_handle 0 1 64
// RTB_DEPENDENCY ema_close_prev PERIOD_CURRENT g_ema_handle 0 2 64
// RTB_DEPENDENCY lwma_fast_low PERIOD_CURRENT g_lwma_fast_handle 0 1 128
// RTB_DEPENDENCY lwma_fast_low_prev PERIOD_CURRENT g_lwma_fast_handle 0 2 128
// RTB_DEPENDENCY lwma_slow_low PERIOD_CURRENT g_lwma_slow_handle 0 1 128
// RTB_DEPENDENCY lwma_slow_low_prev PERIOD_CURRENT g_lwma_slow_handle 0 2 128
// RTB_DEPENDENCY atr PERIOD_CURRENT g_atr_handle 0 1 64
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 20261027;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int InpLwmaSlow = 85;
input int InpLwmaFast = 75;
input int InpEmaPeriod = 5;
input int InpMacdFast = 15;
input int InpMacdSlow = 26;
input int InpMacdSignal = 1;
input int InpAtrPeriod = 14;
input double InpSLAtrMult = 2.0;

SStrategyContext g_ctx;
int g_macd_handle = INVALID_HANDLE;
int g_ema_handle = INVALID_HANDLE;
int g_lwma_fast_handle = INVALID_HANDLE;
int g_lwma_slow_handle = INVALID_HANDLE;
int g_atr_handle = INVALID_HANDLE;
int g_dir = 0;
bool g_entry_uncertain = false;

bool Valid(const double value)
  {
   return MathIsValidNumber(value) && value != EMPTY_VALUE;
  }

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0
      || !Valid(InpRiskPerTrade) || InpRiskPerTrade <= 0.0
      || InpLwmaSlow < 1 || InpLwmaFast < 1 || InpEmaPeriod < 1
      || InpMacdFast < 1 || InpMacdSlow <= InpMacdFast
      || InpMacdSignal < 1 || InpAtrPeriod < 1
      || !Valid(InpSLAtrMult) || InpSLAtrMult <= 0.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_macd_handle = iMACD(_Symbol, _Period, InpMacdFast, InpMacdSlow,
                         InpMacdSignal, PRICE_CLOSE);
   g_ema_handle = iMA(_Symbol, _Period, InpEmaPeriod, 0, MODE_EMA, PRICE_CLOSE);
   g_lwma_fast_handle = iMA(_Symbol, _Period, InpLwmaFast, 0, MODE_LWMA, PRICE_LOW);
   g_lwma_slow_handle = iMA(_Symbol, _Period, InpLwmaSlow, 0, MODE_LWMA, PRICE_LOW);
   g_atr_handle = iATR(_Symbol, _Period, InpAtrPeriod);
   if(g_macd_handle == INVALID_HANDLE || g_ema_handle == INVALID_HANDLE
      || g_lwma_fast_handle == INVALID_HANDLE
      || g_lwma_slow_handle == INVALID_HANDLE
      || g_atr_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_macd_handle != INVALID_HANDLE) IndicatorRelease(g_macd_handle);
   if(g_ema_handle != INVALID_HANDLE) IndicatorRelease(g_ema_handle);
   if(g_lwma_fast_handle != INVALID_HANDLE) IndicatorRelease(g_lwma_fast_handle);
   if(g_lwma_slow_handle != INVALID_HANDLE) IndicatorRelease(g_lwma_slow_handle);
   if(g_atr_handle != INVALID_HANDLE) IndicatorRelease(g_atr_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;
   if(BarsCalculated(g_macd_handle) < InpMacdSlow + InpMacdSignal + 2
      || BarsCalculated(g_ema_handle) < InpEmaPeriod + 2
      || BarsCalculated(g_lwma_fast_handle) < InpLwmaFast + 2
      || BarsCalculated(g_lwma_slow_handle) < InpLwmaSlow + 2
      || BarsCalculated(g_atr_handle) < InpAtrPeriod + 2)
      return;

   double macd1[1], macd2[1], ema1[1], ema2[1];
   double fast1[1], fast2[1], slow1[1], slow2[1], atr[1];
   if(CopyBuffer(g_macd_handle, 0, 1, 1, macd1) != 1
      || CopyBuffer(g_macd_handle, 0, 2, 1, macd2) != 1
      || CopyBuffer(g_ema_handle, 0, 1, 1, ema1) != 1
      || CopyBuffer(g_ema_handle, 0, 2, 1, ema2) != 1
      || CopyBuffer(g_lwma_fast_handle, 0, 1, 1, fast1) != 1
      || CopyBuffer(g_lwma_fast_handle, 0, 2, 1, fast2) != 1
      || CopyBuffer(g_lwma_slow_handle, 0, 1, 1, slow1) != 1
      || CopyBuffer(g_lwma_slow_handle, 0, 2, 1, slow2) != 1
      || CopyBuffer(g_atr_handle, 0, 1, 1, atr) != 1)
      return;
   if(!Valid(macd1[0]) || !Valid(macd2[0])
      || !Valid(ema1[0]) || !Valid(ema2[0])
      || !Valid(fast1[0]) || !Valid(fast2[0])
      || !Valid(slow1[0]) || !Valid(slow2[0])
      || !Valid(atr[0]) || atr[0] <= 0.0)
      return;
   const datetime bar = iTime(_Symbol, g_ctx.tf, 1);
   if(bar <= 0)
      return;
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending))
      return;
   // A broker-side stop release leaves no own exposure: forget the direction.
   if(own == 0)
      g_dir = 0;

   const double upper1 = MathMax(fast1[0], slow1[0]);
   const double lower1 = MathMin(fast1[0], slow1[0]);
   const double upper2 = MathMax(fast2[0], slow2[0]);
   const double lower2 = MathMin(fast2[0], slow2[0]);
   const bool above_both = (ema1[0] > upper1);
   const bool below_both = (ema1[0] < lower1);
   const bool ema_between = (!above_both && !below_both);
   const bool above_both_prev = (ema2[0] > upper2);
   const bool below_both_prev = (ema2[0] < lower2);
   const bool cross_up = (above_both && !above_both_prev);
   const bool cross_dn = (below_both && !below_both_prev);
   const bool macd_pos = (macd1[0] > 0.0);
   const bool macd_neg = (macd1[0] < 0.0);
   const bool macd_turn_down = (macd1[0] < macd2[0]);
   const bool macd_turn_up = (macd1[0] > macd2[0]);
   const bool long_open = (own > 0 && g_dir > 0);
   const bool short_open = (own > 0 && g_dir < 0);
   const bool exit_long = (long_open && (macd_turn_down || !above_both));
   const bool exit_short = (short_open && (macd_turn_up || !below_both));
   const bool exit_now = (exit_long || exit_short);
   const bool flat = (own == 0 && pending == 0 && !g_entry_uncertain);

   const double sl_distance = InpSLAtrMult * atr[0];
   const double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   MqlTick quote;
   if(!SymbolInfoTick(_Symbol, quote) || !Valid(point) || point <= 0.0
      || !Valid(quote.ask) || !Valid(quote.bid) || quote.bid <= 0.0
      || quote.ask < quote.bid || !Valid(sl_distance) || sl_distance <= 0.0)
      return;
   const double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade,
                                          sl_distance / point, 0.01, 1.0);
   const bool sized = (lot > 0.0);
   // Entries are evaluated only from a flat book at the start of the record,
   // so a bar that exits never also enters.
   const bool want_long = (flat && cross_up && macd_pos);
   const bool want_short = (flat && cross_dn && macd_neg);
   const bool risk_skip = ((want_long || want_short) && !sized);
   string decision = "none";
   if(want_long && sized) decision = "long";
   else if(want_short && sized) decision = "short";

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat(
      "bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;"
      "exit=%d;above_both=%d;below_both=%d;ema_between=%d;cross_up=%d;cross_dn=%d;"
      "macd_pos=%d;macd_neg=%d;macd_turn_down=%d;macd_turn_up=%d;"
      "long_open=%d;short_open=%d;flat=%d;sized=%d;risk_skip=%d;"
      "ema=%.10f;upper=%.10f;lower=%.10f;macd=%.10f;macd_prev=%.10f;atr=%.10f",
      TimeToString(bar, TIME_DATE | TIME_SECONDS), decision, own, InpMaxPositions,
      (decision == "none" ? 0.0 : lot), exit_now ? 1 : 0,
      above_both ? 1 : 0, below_both ? 1 : 0, ema_between ? 1 : 0,
      cross_up ? 1 : 0, cross_dn ? 1 : 0, macd_pos ? 1 : 0, macd_neg ? 1 : 0,
      macd_turn_down ? 1 : 0, macd_turn_up ? 1 : 0, long_open ? 1 : 0,
      short_open ? 1 : 0, flat ? 1 : 0, sized ? 1 : 0, risk_skip ? 1 : 0,
      ema1[0], upper1, lower1, macd1[0], macd2[0], atr[0]));

   if(exit_now)
     {
      const int closed = Trade_CloseAllOwn(g_ctx);
      if(closed != own)
         Signal_Log(g_ctx, "exit_blocked", "reason=unconfirmed_close;retry=0");
      return;
     }
   if(decision == "long")
     {
      const double sl = quote.ask - sl_distance;
      if(Trade_OpenLong(g_ctx, lot, sl, 0.0))
         g_dir = 1;
      else
        {
         g_entry_uncertain = true;
         Signal_Log(g_ctx, "entry_blocked", "reason=unconfirmed_long;retry=0");
        }
     }
   else if(decision == "short")
     {
      const double sl = quote.bid + sl_distance;
      if(Trade_OpenShort(g_ctx, lot, sl, 0.0))
         g_dir = -1;
      else
        {
         g_entry_uncertain = true;
         Signal_Log(g_ctx, "entry_blocked", "reason=unconfirmed_short;retry=0");
        }
     }
  }
