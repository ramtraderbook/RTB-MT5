//+------------------------------------------------------------------+
//| trend_pullback_h1.mq5                                            |
//| Frozen professional proof authority supplied before OOS access.  |
//+------------------------------------------------------------------+
// RTB_DEPENDENCY EMA50 PERIOD_H1 g_ema50_handle 0 1 200
// RTB_DEPENDENCY EMA200 PERIOD_H1 g_ema200_handle 0 1 200
// RTB_DEPENDENCY MACD_MAIN PERIOD_H1 g_macd_handle 0 1 35
// RTB_DEPENDENCY MACD_SIGNAL PERIOD_H1 g_macd_handle 1 1 35
// RTB_DEPENDENCY ADX PERIOD_H1 g_adx_handle 0 1 16
// RTB_DEPENDENCY ATR PERIOD_H1 g_atr_handle 0 1 15

#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long   InpMagicNumber    = 20260820;
input int    InpMaxPositions   = 1;
input double InpRiskPerTrade   = 50.0;
input double InpFixedLot       = 0.10;
input bool   InpDiagnosticMode = false;

// Frozen grid: 15, 20, 25 percent of ATR14 around EMA50.
input int PullbackTolerancePct = 20;

SStrategyContext g_ctx;
int g_ema50_handle  = INVALID_HANDLE;
int g_ema200_handle = INVALID_HANDLE;
int g_macd_handle   = INVALID_HANDLE;
int g_adx_handle    = INVALID_HANDLE;
int g_atr_handle    = INVALID_HANDLE;

int OnInit()
  {
   if(PullbackTolerancePct < 15 || PullbackTolerancePct > 25)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_H1,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_ema50_handle  = iMA(_Symbol, PERIOD_H1, 50, 0, MODE_EMA, PRICE_CLOSE);
   g_ema200_handle = iMA(_Symbol, PERIOD_H1, 200, 0, MODE_EMA, PRICE_CLOSE);
   g_macd_handle   = iMACD(_Symbol, PERIOD_H1, 12, 26, 9, PRICE_CLOSE);
   g_adx_handle    = iADX(_Symbol, PERIOD_H1, 14);
   g_atr_handle    = iATR(_Symbol, PERIOD_H1, 14);
   if(g_ema50_handle == INVALID_HANDLE || g_ema200_handle == INVALID_HANDLE
      || g_macd_handle == INVALID_HANDLE || g_adx_handle == INVALID_HANDLE
      || g_atr_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_ema50_handle != INVALID_HANDLE)
      IndicatorRelease(g_ema50_handle);
   if(g_ema200_handle != INVALID_HANDLE)
      IndicatorRelease(g_ema200_handle);
   if(g_macd_handle != INVALID_HANDLE)
      IndicatorRelease(g_macd_handle);
   if(g_adx_handle != INVALID_HANDLE)
      IndicatorRelease(g_adx_handle);
   if(g_atr_handle != INVALID_HANDLE)
      IndicatorRelease(g_atr_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;

   double ema50[], ema200[], macd_main[], macd_signal[], adx[], atr[];
   ArraySetAsSeries(ema50, true);
   ArraySetAsSeries(ema200, true);
   ArraySetAsSeries(macd_main, true);
   ArraySetAsSeries(macd_signal, true);
   ArraySetAsSeries(adx, true);
   ArraySetAsSeries(atr, true);
   if(CopyBuffer(g_ema50_handle, 0, 1, 2, ema50) < 2)
      return;
   if(CopyBuffer(g_ema200_handle, 0, 1, 2, ema200) < 2)
      return;
   if(CopyBuffer(g_macd_handle, 0, 1, 2, macd_main) < 2)
      return;
   if(CopyBuffer(g_macd_handle, 1, 1, 2, macd_signal) < 2)
      return;
   if(CopyBuffer(g_adx_handle, 0, 1, 2, adx) < 2)
      return;
   if(CopyBuffer(g_atr_handle, 0, 1, 1, atr) < 1)
      return;

   const double closed_low = iLow(_Symbol, PERIOD_H1, 1);
   const double closed_close = iClose(_Symbol, PERIOD_H1, 1);
   const double tolerance = atr[0] * PullbackTolerancePct / 100.0;
   const bool trend = ema50[0] > ema200[0];
   const bool strength = adx[0] > 25.0 && adx[0] > adx[1];
   const bool touched = closed_low <= ema50[0] + tolerance;
   const bool leaving = closed_close > ema50[0];
   const bool momentum = macd_main[0] > 0.0
                      && macd_main[0] > macd_signal[0];
   const bool long_signal = trend && strength && touched && leaving && momentum;

   Signal_Log(g_ctx, "SIGNAL_EVAL",
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;"
                           "max_positions=%d;lot=%.2f;trend_pullback_long=%.1f",
                           TimeToString(iTime(_Symbol, PERIOD_H1, 1),
                                        TIME_DATE | TIME_SECONDS),
                           long_signal ? "long" : "none",
                           Ownership_CountOwn(g_ctx), g_ctx.max_positions,
                           InpFixedLot, long_signal ? 1.0 : 0.0));

   if(!long_signal || Ownership_CountOwn(g_ctx) >= g_ctx.max_positions)
      return;
   const double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   const int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   const double risk_distance = 1.5 * atr[0];
   if(!MathIsValidNumber(ask) || !MathIsValidNumber(risk_distance)
      || ask <= 0.0 || risk_distance <= 0.0)
      return;
   const double sl = NormalizeDouble(ask - risk_distance, digits);
   const double tp = NormalizeDouble(ask + 2.0 * risk_distance, digits);
   if(!Trade_OpenLong(g_ctx, InpFixedLot, sl, tp))
      return;
  }
//+------------------------------------------------------------------+
