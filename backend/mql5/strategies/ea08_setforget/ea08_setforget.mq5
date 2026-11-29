#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// EA08-setforget r1. Tester-only; pending lifecycle requires program custody.
// Risk is projected initial price-stop loss, excluding costs and gap effects.
// RTB_DEPENDENCY sma50 PERIOD_CURRENT g_sma50 0 1 61
// RTB_DEPENDENCY sma50_previous PERIOD_CURRENT g_sma50 0 11 61
// RTB_DEPENDENCY sma200 PERIOD_CURRENT g_sma200 0 1 201
input long InpMagicNumber = 2026120108;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int AtrPeriod = 14;

SStrategyContext ctx;
int g_sma50 = INVALID_HANDLE;
int g_sma200 = INVALID_HANDLE;
datetime g_pending_bar = 0;

// Representation tolerance only; it never represents an instrument tick.
double PriceEpsilon(const double price)
  {
   return 8.0 * DBL_EPSILON * MathMax(1.0, MathAbs(price));
  }

// The caller provides a verified integral distance in trade ticks.
double SizeForLossTicks(const long ticks)
  {
   const double value = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE_LOSS);
   const double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   const double minimum = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   const double maximum = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   if(ticks <= 0 || !MathIsValidNumber(value) || value <= 0.0 ||
      !MathIsValidNumber(step) || step <= 0.0 || !MathIsValidNumber(minimum) || minimum <= 0.0 ||
      !MathIsValidNumber(maximum) || maximum < minimum) return 0.0;
   const double unit_risk = (double)ticks * value;
   if(!MathIsValidNumber(unit_risk) || unit_risk <= 0.0) return 0.0;
   const double count = MathFloor(MathMin(50.0 / unit_risk, maximum) / step + 1e-8);
   if(!MathIsValidNumber(count) || count <= 0.0 || count > 9007199254740991.0) return 0.0;
   double lot = count * step;
   // Floating-point reconstruction may round up: never exceed the budget.
   if(lot * unit_risk > 50.0 || lot > maximum) lot = (count - 1.0) * step;
   if(!MathIsValidNumber(lot) || lot < minimum || lot > maximum || lot <= 0.0 ||
      lot * unit_risk > 50.0) return 0.0;
   return lot;
  }

// Fixed chart-relative warm-up makes the seed independent of the RUN dates.
// Shift 0 is never a True Range input. The oldest range needs one older close.
const int EA08_WILDER_HISTORY = 512;
const int EA08_RATES_REQUIRED = EA08_WILDER_HISTORY + 2;

double TrueRangeAt(const MqlRates &bars[], const int shift)
  {
   return MathMax(bars[shift].high - bars[shift].low,
                  MathMax(MathAbs(bars[shift].high - bars[shift + 1].close),
                          MathAbs(bars[shift].low - bars[shift + 1].close)));
  }

bool CalculateWilderAtr(const MqlRates &bars[], const int period, double &atr)
  {
   atr = 0.0;
   if(ArraySize(bars) != EA08_RATES_REQUIRED || period < 1 || period >= EA08_WILDER_HISTORY)
      return false;
   double seed = 0.0;
   for(int shift = EA08_WILDER_HISTORY; shift > EA08_WILDER_HISTORY - period; shift--)
      seed += TrueRangeAt(bars, shift);
   atr = seed / period;
   for(int shift = EA08_WILDER_HISTORY - period; shift >= 1; shift--)
      atr = (atr * (period - 1) + TrueRangeAt(bars, shift)) / period;
   return MathIsValidNumber(atr) && atr > 0.0;
  }

int OnInit()
  {
   if(!MQLInfoInteger(MQL_TESTER)) return INIT_FAILED;
   if((AtrPeriod != 12 && AtrPeriod != 14 && AtrPeriod != 16) ||
      InpMaxPositions != 1 || InpFixedLot != 0.0 ||
      !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade != 50.0 ||
      AccountInfoString(ACCOUNT_CURRENCY) != "USD") return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_sma50 = iMA(_Symbol, _Period, 50, 0, MODE_SMA, PRICE_CLOSE);
   g_sma200 = iMA(_Symbol, _Period, 200, 0, MODE_SMA, PRICE_CLOSE);
   if(g_sma50 == INVALID_HANDLE || g_sma200 == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_sma50 != INVALID_HANDLE) IndicatorRelease(g_sma50);
   if(g_sma200 != INVALID_HANDLE) IndicatorRelease(g_sma200);
  }

void OnTick()
  {
   if(!Trade_ServiceOwnLimits(ctx)) return;
   if(Context_IsNewBar(ctx)) g_pending_bar = ctx.last_bar_time;
   if(g_pending_bar == 0) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 0, EA08_RATES_REQUIRED, bars) != EA08_RATES_REQUIRED) return;
   if(bars[0].time != g_pending_bar) return;
   for(int k = 0; k < EA08_RATES_REQUIRED; k++)
     {
      if(bars[k].time <= 0 || (k > 0 && bars[k].time >= bars[k-1].time) ||
         !MathIsValidNumber(bars[k].open) || !MathIsValidNumber(bars[k].high) ||
         !MathIsValidNumber(bars[k].low) || !MathIsValidNumber(bars[k].close) ||
         bars[k].low <= 0.0 || bars[k].high < bars[k].low ||
         bars[k].open < bars[k].low || bars[k].open > bars[k].high ||
         bars[k].close < bars[k].low || bars[k].close > bars[k].high) return;
     }
   double atr, sma50[], sma200[];
   if(!CalculateWilderAtr(bars, AtrPeriod, atr)) return;
   ArraySetAsSeries(sma50, true);
   ArraySetAsSeries(sma200, true);
   if(BarsCalculated(g_sma50) < 61 || BarsCalculated(g_sma200) < 201) return;
   if(CopyBuffer(g_sma50, 0, 1, 11, sma50) != 11 || CopyBuffer(g_sma200, 0, 1, 1, sma200) != 1)
      return;
   if(!MathIsValidNumber(sma50[0]) || !MathIsValidNumber(sma50[10]) ||
      !MathIsValidNumber(sma200[0]) || sma50[0] == EMPTY_VALUE || sma50[10] == EMPTY_VALUE ||
      sma200[0] == EMPTY_VALUE || sma50[0] <= 0.0 || sma50[10] <= 0.0 || sma200[0] <= 0.0) return;
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(ctx, own, pending)) return;
   bool recent_close = false;
   datetime now = TimeCurrent();
   if(now < bars[0].time || !Trade_ReadOwnCloseBetween(ctx, bars[3].time, now, recent_close)) return;

   double range = bars[1].high - bars[1].low;
   double body = MathAbs(bars[1].close - bars[1].open);
   const double price_epsilon = PriceEpsilon(MathMax(bars[1].high, bars[2].high));
   bool buy_pin = range + price_epsilon >= 0.8 * atr && MathMin(bars[1].open, bars[1].close) - bars[1].low + price_epsilon >= 0.6 * range && body <= 0.35 * range + price_epsilon;
   bool sell_pin = range + price_epsilon >= 0.8 * atr && bars[1].high - MathMax(bars[1].open, bars[1].close) + price_epsilon >= 0.6 * range && body <= 0.35 * range + price_epsilon;
   bool buy_engulf = range + price_epsilon >= 0.8 * atr && bars[2].close < bars[2].open && bars[1].close > bars[1].open && bars[1].close >= bars[2].open && bars[1].open <= bars[2].close && body + price_epsilon >= 0.8 * atr;
   bool sell_engulf = range + price_epsilon >= 0.8 * atr && bars[2].close > bars[2].open && bars[1].close < bars[1].open && bars[1].close <= bars[2].open && bars[1].open >= bars[2].close && body + price_epsilon >= 0.8 * atr;
   int low_index = 0, high_index = 0;
   double low_distance = DBL_MAX, high_distance = DBL_MAX;
   // Series shift 1 is the signal: j=5 has four completed newer bars.
   for(int j = 5; j <= 151; j++)
     {
      bool low = true, high = true;
      for(int n = 1; n <= 4; n++)
        {
         if(bars[j].low >= bars[j-n].low || bars[j].low >= bars[j+n].low) low = false;
         if(bars[j].high <= bars[j-n].high || bars[j].high <= bars[j+n].high) high = false;
        }
      double ld = MathAbs(bars[1].low - bars[j].low);
      double hd = MathAbs(bars[1].high - bars[j].high);
      // Scanning newest first keeps an equal-distance pivot at its newer shift.
      // This price-scale tolerance covers binary subtraction, not a full tick.
      if(low && ld <= 0.5 * atr + price_epsilon && ld + price_epsilon < low_distance)
        { low_distance = ld; low_index = j; }
      if(high && hd <= 0.5 * atr + price_epsilon && hd + price_epsilon < high_distance)
        { high_distance = hd; high_index = j; }
     }
   const bool buy_context = low_index > 0 && (bars[1].close > sma200[0] || sma50[0] > sma50[10]);
   const bool sell_context = high_index > 0 && (bars[1].close < sma200[0] || sma50[0] < sma50[10]);
   const bool buy_pin_setup = buy_pin && buy_context;
   const bool sell_pin_setup = sell_pin && sell_context;
   // A qualifying pin has priority even if the opposing engulf also qualifies.
   const bool pin = buy_pin_setup || sell_pin_setup;
   const bool buy = pin ? buy_pin_setup : (buy_engulf && buy_context);
   const bool sell = pin ? sell_pin_setup : (sell_engulf && sell_context);
   const int side = buy == sell ? 0 : (buy ? 1 : -1);
   if(side == 0 || own != 0 || pending != 0 || recent_close || Trade_IsBlocked())
     {
      g_pending_bar = 0;
      if(InpDiagnosticMode) Signal_Log(ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=none;own_count=%d;max_positions=%d;lot=0;buy=%d;sell=%d;cooldown=%d", TimeToString(bars[1].time, TIME_DATE|TIME_SECONDS), own, InpMaxPositions, buy, sell, recent_close));
      return;
     }
   MqlTick quote;
   if(!SymbolInfoTick(_Symbol, quote) || quote.time <= 0 || !MathIsValidNumber(quote.bid) || !MathIsValidNumber(quote.ask) || quote.bid <= 0.0 || quote.ask < quote.bid) return;
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 2.0 * price_epsilon || _Point <= 0.0) return;
   double raw_entry = pin ? (bars[1].high + bars[1].low) / 2.0 : (side == 1 ? quote.ask : quote.bid);
   double entry = pin ? NormalizeDouble(MathRound(raw_entry / tick_size) * tick_size, _Digits) : raw_entry;
   double raw_sl = side == 1 ? MathMin(bars[1].low, bars[low_index].low) - 0.1 * atr : MathMax(bars[1].high, bars[high_index].high) + 0.1 * atr;
   const double sl_steps = raw_sl / tick_size;
   const double nearest_sl_step = MathRound(sl_steps);
   // Do not move a stop already on-grid an extra tick due to binary rounding.
   const double stop_step = MathAbs(sl_steps - nearest_sl_step) <= 1e-8 ? nearest_sl_step
                            : (side == 1 ? MathFloor(sl_steps) : MathCeil(sl_steps));
   const double sl = NormalizeDouble(stop_step * tick_size, _Digits);
   const double entry_grid = entry / tick_size;
   const double stop_grid = sl / tick_size;
   if(!MathIsValidNumber(entry_grid) || !MathIsValidNumber(stop_grid) || entry_grid <= 0.0 || stop_grid <= 0.0 ||
      entry_grid > 9007199254740991.0 || stop_grid > 9007199254740991.0 ||
      MathAbs(entry - MathRound(entry_grid) * tick_size) > price_epsilon ||
      MathAbs(sl - MathRound(stop_grid) * tick_size) > price_epsilon) return;
   const long entry_ticks = (long)MathRound(entry_grid);
   const long stop_ticks = (long)MathRound(stop_grid);
   const long distance_ticks = side * (entry_ticks - stop_ticks);
   const double distance = (double)distance_ticks * tick_size;
   double tp = NormalizeDouble(MathRound((entry + side * 2.0 * distance) / tick_size) * tick_size, _Digits);
   if(!MathIsValidNumber(entry) || !MathIsValidNumber(sl) || !MathIsValidNumber(tp) || entry <= 0.0 || sl <= 0.0 || tp <= 0.0 ||
      distance + price_epsilon < 0.5 * atr || distance - price_epsilon > 3.0 * atr || side * (tp - entry) <= 0.0)
     { if(pin) g_pending_bar = 0; return; }
   if(pin && ((side == 1 && entry >= quote.ask) || (side == -1 && entry <= quote.bid))) return;
   if(!pin && ((side == 1 && (sl >= quote.bid || tp <= quote.ask)) || (side == -1 && (sl <= quote.ask || tp >= quote.bid)))) return;
   double lot = SizeForLossTicks(distance_ticks);
   if(!MathIsValidNumber(lot) || lot <= 0.0) return;
   g_pending_bar = 0; // Commit before dispatch
   if(InpDiagnosticMode) Signal_Log(ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;pin=%d;buy=%d;sell=%d", TimeToString(bars[1].time, TIME_DATE|TIME_SECONDS), side == 1 ? "long" : "short", own, InpMaxPositions, lot, pin, buy, sell));
   if(pin)
     {
      ENUM_ORDER_TYPE order_side = side == 1 ? ORDER_TYPE_BUY_LIMIT : ORDER_TYPE_SELL_LIMIT;
      string intent = StringFormat("ea08-%I64d-%d", (long)bars[1].time, side);
      if(!Trade_PlaceOwnLimit(ctx, order_side, entry, sl, tp, lot, intent, InpRiskPerTrade)) return;
     }
   else if(side == 1)
     {
      const ENUM_TRADE_MARKET_RESULT result = Trade_OpenLongChecked(ctx, lot, sl, tp);
      if(result != TRADE_MARKET_FILLED) return;
     }
   else
     {
      const ENUM_TRADE_MARKET_RESULT result = Trade_OpenShortChecked(ctx, lot, sl, tp);
      if(result != TRADE_MARKET_FILLED) return;
     }
  }

double OnTester(){ return Trade_FinalizeOwnLimits(ctx) ? 1.0 : 0.0; }
