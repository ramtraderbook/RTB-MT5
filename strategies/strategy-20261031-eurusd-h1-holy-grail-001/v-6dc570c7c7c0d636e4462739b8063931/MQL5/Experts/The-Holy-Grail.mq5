#property strict

// RTB_DEPENDENCY ema_closed PERIOD_CURRENT g_ema_handle 0 1 300
// RTB_DEPENDENCY ema_previous PERIOD_CURRENT g_ema_handle 0 2 300
// RTB_DEPENDENCY adx_closed PERIOD_CURRENT g_adx_handle 0 1 300
// RTB_DEPENDENCY adx_previous PERIOD_CURRENT g_adx_handle 0 2 300
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026103101;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.10;
input bool InpDiagnosticMode = false;
input int InpEMAPeriod = 20;
input int InpADXPeriod = 14;
input double InpADXEntryLevel = 30.0;
input double InpADXFlatLevel = 15.0;
input double InpADXExitLevel = 50.0;

SStrategyContext g_ctx;
int g_ema_handle = INVALID_HANDLE;
int g_adx_handle = INVALID_HANDLE;
bool g_exit_requested = false;

int OnInit()
  {
   if(InpEMAPeriod < 2 || InpADXPeriod < 2
      || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0
      || !MathIsValidNumber(InpADXEntryLevel)
      || !MathIsValidNumber(InpADXFlatLevel)
      || !MathIsValidNumber(InpADXExitLevel)
      || InpADXFlatLevel < 0.0 || InpADXFlatLevel >= InpADXEntryLevel
      || InpADXEntryLevel >= InpADXExitLevel || InpADXExitLevel > 100.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_ema_handle = iMA(_Symbol, PERIOD_CURRENT, InpEMAPeriod, 0, MODE_EMA, PRICE_CLOSE);
   g_adx_handle = iADX(_Symbol, PERIOD_CURRENT, InpADXPeriod);
   if(g_ema_handle == INVALID_HANDLE || g_adx_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_ema_handle != INVALID_HANDLE)
      IndicatorRelease(g_ema_handle);
   if(g_adx_handle != INVALID_HANDLE)
      IndicatorRelease(g_adx_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;

   int own_positions = 0;
   int own_pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own_positions, own_pending))
      return;

   MqlRates bars[];
   double ema[];
   double adx[];
   ArraySetAsSeries(bars, true);
   ArraySetAsSeries(ema, true);
   ArraySetAsSeries(adx, true);
   if(CopyRates(_Symbol, _Period, 1, 2, bars) != 2)
      return;
   if(CopyBuffer(g_ema_handle, 0, 1, 2, ema) != 2)
      return;
   if(CopyBuffer(g_adx_handle, 0, 1, 2, adx) != 2)
      return;
   if(!MathIsValidNumber(ema[0]) || !MathIsValidNumber(ema[1])
      || !MathIsValidNumber(adx[0]) || !MathIsValidNumber(adx[1])
      || ema[0] <= 0.0 || ema[1] <= 0.0
      || adx[0] < 0.0 || adx[0] > 100.0
      || adx[1] < 0.0 || adx[1] > 100.0)
      return;

   const bool trend_up = ema[0] > ema[1];
   const bool trend_down = ema[0] < ema[1];
   const bool cross_up = bars[1].close < ema[1] && bars[0].close > ema[0];
   const bool cross_down = bars[1].close > ema[1] && bars[0].close < ema[0];
   const bool adx_flat = adx[0] <= InpADXFlatLevel;
   const bool adx_entry = adx[0] > InpADXEntryLevel && adx[0] > adx[1];
   const bool exit_turn = adx[1] >= InpADXExitLevel && adx[0] < adx[1];
   const bool had_position = own_positions > 0;
   const bool flat_book = own_positions == 0 && own_pending == 0;
   if(!had_position)
      g_exit_requested = false;
   if(had_position && exit_turn)
      g_exit_requested = true;

   bool exit_done = false;
   bool exit_blocked = false;
   const bool exit_pending = g_exit_requested;
   if(g_exit_requested)
     {
      if(Trade_CloseAllOwn(g_ctx) == own_positions)
        {
         int remaining_positions = 0;
         int remaining_pending = 0;
         if(Trade_ReadOwnBook(g_ctx, remaining_positions, remaining_pending)
            && remaining_positions == 0)
           {
            exit_done = true;
            g_exit_requested = false;
           }
        }
      if(!exit_done)
         exit_blocked = true;
     }

   double lot = 0.0;
   double stop = 0.0;
   bool risk_ok = false;
   string signal = "none";
   if(flat_book && !exit_pending && !adx_flat && adx_entry)
     {
      MqlTick quote;
      const double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
      if(SymbolInfoTick(_Symbol, quote) && MathIsValidNumber(point) && point > 0.0
         && MathIsValidNumber(quote.ask) && MathIsValidNumber(quote.bid)
         && quote.ask > 0.0 && quote.bid > 0.0 && quote.ask >= quote.bid)
        {
         if(trend_up && cross_up)
           {
            stop = MathMin(bars[0].low, bars[1].low);
            if(MathIsValidNumber(stop) && stop > 0.0 && stop < quote.bid)
              {
               lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (quote.ask - stop) / point);
               if(lot > 0.0)
                 {
                  risk_ok = true;
                  signal = "long";
                 }
              }
           }
         else if(trend_down && cross_down)
           {
            stop = MathMax(bars[0].high, bars[1].high);
            if(MathIsValidNumber(stop) && stop > quote.ask)
              {
               lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (stop - quote.bid) / point);
               if(lot > 0.0)
                 {
                  risk_ok = true;
                  signal = "short";
                 }
              }
           }
        }
     }

   Signal_Log(g_ctx, "SIGNAL_EVAL",
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;exit=%d;trend_up=%d;trend_down=%d;cross_up=%d;cross_down=%d;adx_entry=%d;adx_flat=%d;flat_book=%d;risk_ok=%d;exit_turn=%d;had_position=%d;exit_pending=%d;exit_blocked=%d;ema_current=%.10f;ema_previous=%.10f;adx_current=%.8f;adx_previous=%.8f",
                           TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS),
                           signal, own_positions, InpMaxPositions, lot, (int)exit_done,
                           (int)trend_up, (int)trend_down, (int)cross_up, (int)cross_down,
                           (int)adx_entry, (int)adx_flat, (int)flat_book, (int)risk_ok,
                           (int)exit_turn, (int)had_position, (int)exit_pending,
                           (int)exit_blocked, ema[0], ema[1], adx[0], adx[1]));

   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx, lot, stop, 0.0))
         return;
     }
   else if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx, lot, stop, 0.0))
         return;
     }
  }
