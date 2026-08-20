//+------------------------------------------------------------------+
//| mean_reversion_h1.mq5                                            |
//| Frozen professional proof authority supplied before OOS access.  |
//+------------------------------------------------------------------+
// RTB_DEPENDENCY BB_MIDDLE PERIOD_H1 g_bands_handle 0 1 22
// RTB_DEPENDENCY BB_UPPER PERIOD_H1 g_bands_handle 1 1 22
// RTB_DEPENDENCY BB_LOWER PERIOD_H1 g_bands_handle 2 1 22
// RTB_DEPENDENCY RSI PERIOD_H1 g_rsi_handle 0 1 16
// RTB_DEPENDENCY ADX PERIOD_H1 g_adx_handle 0 1 16
// RTB_DEPENDENCY ATR PERIOD_H1 g_atr_handle 0 1 15

#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long   InpMagicNumber    = 20260821;
input int    InpMaxPositions   = 1;
input double InpRiskPerTrade   = 50.0;
input double InpFixedLot       = 0.10;
input bool   InpDiagnosticMode = false;

// Frozen grid: 12, 24, or 36 completed H1 bars.
input int TimeStopBars = 24;

SStrategyContext g_ctx;
int g_bands_handle = INVALID_HANDLE;
int g_rsi_handle   = INVALID_HANDLE;
int g_adx_handle   = INVALID_HANDLE;
int g_atr_handle   = INVALID_HANDLE;
int g_position_direction = 0;
int g_bars_held = 0;

int OnInit()
  {
   if(TimeStopBars < 12 || TimeStopBars > 36 || (TimeStopBars % 12) != 0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_H1,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_bands_handle = iBands(_Symbol, PERIOD_H1, 20, 0, 2.0, PRICE_CLOSE);
   g_rsi_handle   = iRSI(_Symbol, PERIOD_H1, 14, PRICE_CLOSE);
   g_adx_handle   = iADX(_Symbol, PERIOD_H1, 14);
   g_atr_handle   = iATR(_Symbol, PERIOD_H1, 14);
   if(g_bands_handle == INVALID_HANDLE || g_rsi_handle == INVALID_HANDLE
      || g_adx_handle == INVALID_HANDLE || g_atr_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_bands_handle != INVALID_HANDLE)
      IndicatorRelease(g_bands_handle);
   if(g_rsi_handle != INVALID_HANDLE)
      IndicatorRelease(g_rsi_handle);
   if(g_adx_handle != INVALID_HANDLE)
      IndicatorRelease(g_adx_handle);
   if(g_atr_handle != INVALID_HANDLE)
      IndicatorRelease(g_atr_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;

   double middle[], upper[], lower[], rsi[], adx[], atr[];
   ArraySetAsSeries(middle, true);
   ArraySetAsSeries(upper, true);
   ArraySetAsSeries(lower, true);
   ArraySetAsSeries(rsi, true);
   ArraySetAsSeries(adx, true);
   ArraySetAsSeries(atr, true);
   if(CopyBuffer(g_bands_handle, 0, 1, 2, middle) < 2
      || CopyBuffer(g_bands_handle, 1, 1, 2, upper) < 2
      || CopyBuffer(g_bands_handle, 2, 1, 2, lower) < 2
      || CopyBuffer(g_rsi_handle, 0, 1, 2, rsi) < 2
      || CopyBuffer(g_adx_handle, 0, 1, 2, adx) < 2
      || CopyBuffer(g_atr_handle, 0, 1, 1, atr) < 1)
      return;

   const double returned_close = iClose(_Symbol, PERIOD_H1, 1);
   const double setup_close = iClose(_Symbol, PERIOD_H1, 2);
   const bool returned_inside = returned_close >= lower[0]
                             && returned_close <= upper[0];
   const bool long_signal = setup_close < lower[1] && rsi[1] < 30.0
                         && adx[1] < 25.0 && returned_inside;
   const bool short_signal = setup_close > upper[1] && rsi[1] > 70.0
                          && adx[1] < 25.0 && returned_inside;

   Signal_Log(g_ctx, "SIGNAL_EVAL",
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;"
                           "max_positions=%d;lot=%.2f;mean_reversion_long=%.1f;"
                           "mean_reversion_short=%.1f",
                           TimeToString(iTime(_Symbol, PERIOD_H1, 1),
                                        TIME_DATE | TIME_SECONDS),
                           long_signal ? "long" : (short_signal ? "short" : "none"),
                           Ownership_CountOwn(g_ctx), g_ctx.max_positions,
                           InpFixedLot, long_signal ? 1.0 : 0.0,
                           short_signal ? 1.0 : 0.0));

   const int own_count = Ownership_CountOwn(g_ctx);
   if(own_count > 0)
     {
      g_bars_held++;
      const bool rsi_exit = (g_position_direction > 0
                             && rsi[1] < 50.0 && rsi[0] >= 50.0)
                         || (g_position_direction < 0
                             && rsi[1] > 50.0 && rsi[0] <= 50.0);
      if((rsi_exit || g_bars_held >= TimeStopBars)
         && Trade_CloseAllOwn(g_ctx) >= 1)
        {
         g_position_direction = 0;
         g_bars_held = 0;
        }
      return;
     }

   g_position_direction = 0;
   g_bars_held = 0;
   if((!long_signal && !short_signal) || atr[0] <= 0.0)
      return;

   const double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   const double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   const double risk_distance = 1.5 * atr[0];
   const int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   if(!MathIsValidNumber(ask) || !MathIsValidNumber(bid)
      || !MathIsValidNumber(risk_distance) || risk_distance <= 0.0)
      return;

   if(long_signal && middle[0] > ask)
     {
      const double sl = NormalizeDouble(ask - risk_distance, digits);
      const double tp = NormalizeDouble(middle[0], digits);
      if(Trade_OpenLong(g_ctx, InpFixedLot, sl, tp))
        {
         g_position_direction = 1;
         g_bars_held = 0;
        }
     }
   else if(short_signal && middle[0] < bid)
     {
      const double sl = NormalizeDouble(bid + risk_distance, digits);
      const double tp = NormalizeDouble(middle[0], digits);
      if(Trade_OpenShort(g_ctx, InpFixedLot, sl, tp))
        {
         g_position_direction = -1;
         g_bars_held = 0;
        }
     }
  }
//+------------------------------------------------------------------+
