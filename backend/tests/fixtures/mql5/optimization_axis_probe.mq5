//+------------------------------------------------------------------+
//|  optimization_axis_probe.mq5                                     |
//|                                                                  |
//|  Operator fixture for the GATED live optimization test            |
//|  (`test_orchestrator_live_e2e.py::                                |
//|  test_run_optimization_against_a_real_research_terminal`), pointed |
//|  at via `RTB_LIVE_OPTIMIZATION_EX5_PATH`.                         |
//|                                                                  |
//|  ITS ONE JOB: declare a REAL input named `period` whose value      |
//|  measurably changes the backtest, so a live optimization run can   |
//|  prove that each grid point's own `.set` file actually reached the |
//|  EA and that per-point results are attributed to the right point.  |
//|                                                                  |
//|  It is NOT this fixture's job to be profitable -- see "ON          |
//|  PROFITABILITY" below. It is a PROBE, not a candidate.             |
//|                                                                  |
//|  WHY IT EXISTS. Before it, the only EA available to that test was  |
//|  `RtbSmokeTest.ex5`, which declares NO `period` input. MT5 ignores |
//|  a `.set` entry naming an input the EA does not have, so all three |
//|  grid points produced BYTE-IDENTICAL results -- measured           |
//|  2026-07-29 over the test's own window: 2592 trades, net_profit    |
//|  -1435.62, max_drawdown 1504.31, the same on every point. A test   |
//|  passing on three identical points proves nothing about            |
//|  optimization: `best_index` is arbitrary when every point ties.    |
//|                                                                  |
//|  The input name must match the grid's parameter key VERBATIM. The  |
//|  `.set` writer (`rtb.tester.config_gen.write_ea_set_file()`) emits |
//|  the mapping key unchanged, so `{"period": 13}` only reaches this  |
//|  EA because the input is literally called `period`. Renaming it    |
//|  silently disconnects the `.set` file and every grid point         |
//|  collapses back to the compiled default -- the exact failure this  |
//|  fixture exists to make impossible.                               |
//|                                                                  |
//|  ON PROFITABILITY, and why the test no longer requires it. Making  |
//|  the DEFAULT objective (`net_profit / max_drawdown`) select a best |
//|  point requires an EA that PROFITS over one fixed historical       |
//|  window (EURUSD M15, 2023-01-01..2023-06-01). Two mechanisms were  |
//|  written and measured honestly, and both lost:                     |
//|                                                                  |
//|    RSI mean reversion (25/75):  95/77/61 trades,                   |
//|                                 net_profit -65.31/-200.21/-152.19  |
//|    Donchian breakout:           25/25/25 trades,                   |
//|                                 net_profit -494.53/-567.39/-781.99 |
//|                                                                  |
//|  The RSI variant lost about 0.69 per trade on 0.10 lots -- roughly |
//|  one spread -- meaning its GROSS edge was approximately zero and   |
//|  the result was transaction cost, not signal. Continuing to move   |
//|  thresholds until one draw came out positive would have been       |
//|  fitting a fixture to a window, and the resulting green would have |
//|  measured that fit rather than the optimizer. So the test now      |
//|  injects its own sign-agnostic objective and asserts the           |
//|  properties only a live run can establish; the default objective's |
//|  profit filter is pure Python and is unit-tested without a         |
//|  terminal. See the test for the full argument.                     |
//|                                                                  |
//|  Do NOT re-tune this fixture to chase a positive net_profit. If a  |
//|  genuinely profitable candidate ever comes out of the research     |
//|  factory, point the env var at THAT and the same test still passes |
//|  -- its assertions hold for a winning candidate too.               |
//|                                                                  |
//|  Deterministic given the same price history: acts once per closed  |
//|  bar, fixed lot, no randomness, no time-of-day dependence.         |
//+------------------------------------------------------------------+
#property copyright "RTB-MT5"
#property version   "1.00"
#property strict
#property description "Axis probe for the gated live optimization test: declares a real 'period' input so grid points measurably differ. Not a strategy, not tuned for profit."

#include <Trade/Trade.mqh>

//--- THE optimized axis. Named to match the grid's parameter key
//--- verbatim (see the header). This is the only quantity the test's
//--- grid varies.
input int    period            = 14;  // Breakout lookback, in scale units

input double InpLots           = 0.10; // Fixed volume per trade
input int    InpLookbackScale  = 16;   // Bars per unit of `period` (see below)
input int    InpMaxHoldBars    = 960;  // Hard bar cap on any single position

//--- ON `InpLookbackScale`. `period` is a lookback in BARS and the grid
//--- varies it over {13, 14, 15}. On M15 that is under four hours --
//--- far too short for a range break, which would fire on noise. The
//--- scale factor turns it into a multi-day lookback while keeping
//--- `period` the ONLY optimized quantity and keeping its effect
//--- monotone. It is a declared unit conversion, not a second tuning
//--- knob: the three grid points differ solely because of `period`.

CTrade   trade;
datetime last_bar_time = 0;
int      bars_seen     = 0;
int      entry_bar     = -1;
int      lookback      = 0;

int OnInit()
  {
   // Refuse an unusable parameterisation explicitly, so an out-of-range
   // grid point fails as a tester init error rather than as a silent
   // no-trade run that an objective would then read as merely
   // "unprofitable" -- a wrong diagnosis of a configuration fault.
   if(period < 1 || InpLookbackScale < 1)
      return(INIT_PARAMETERS_INCORRECT);

   lookback = period * InpLookbackScale;
   if(lookback < 2)
      return(INIT_PARAMETERS_INCORRECT);

   trade.SetExpertMagicNumber(20260729);
   trade.SetTypeFillingBySymbol(_Symbol);
   return(INIT_SUCCEEDED);
  }

void OnTick()
  {
   // Act once per COMPLETED bar: deterministic, cheap in the tester, and
   // it keeps the trade count a function of the signal rather than of
   // tick density (which varies between brokers and tick models).
   datetime current_bar = iTime(_Symbol, _Period, 0);
   if(current_bar == last_bar_time)
      return;
   last_bar_time = current_bar;
   bars_seen++;

   // Bar 0 is the forming bar and bar 1 is the bar being TESTED, so the
   // range window starts at bar 2 and the earliest usable bar count is
   // lookback + 2.
   if(bars_seen <= lookback + 2)
      return;

   // Extremes of the lookback window, starting at bar 2 -- the window
   // MUST exclude bar 1, whose close is compared against it. Including
   // it makes `last_close > range_high` structurally impossible (a bar's
   // close cannot exceed the highest high of a window containing that
   // same bar), which is exactly the off-by-one that produced zero
   // trades on all three grid points when this fixture was first
   // measured.
   int highest_shift = iHighest(_Symbol, _Period, MODE_HIGH, lookback, 2);
   int lowest_shift  = iLowest(_Symbol, _Period, MODE_LOW, lookback, 2);
   if(highest_shift < 0 || lowest_shift < 0)
      return;

   double range_high = iHigh(_Symbol, _Period, highest_shift);
   double range_low  = iLow(_Symbol, _Period, lowest_shift);
   double last_close = iClose(_Symbol, _Period, 1);
   if(range_high <= 0.0 || range_low <= 0.0 || last_close <= 0.0)
      return;

   bool break_up   = last_close > range_high;
   bool break_down = last_close < range_low;

   if(PositionSelect(_Symbol))
     {
      long position_type = PositionGetInteger(POSITION_TYPE);

      // Exit on an OPPOSING break -- the same signal that would open the
      // other side closes this one, so the rule is always in exactly one
      // state and never holds two views at once.
      bool reversed =
         (position_type == POSITION_TYPE_BUY  && break_down) ||
         (position_type == POSITION_TYPE_SELL && break_up);

      // The bar cap is not a stop-loss: it bounds how long a single
      // position can stay open when no opposing break ever arrives, so
      // one trade cannot dominate the whole window's result.
      if(reversed || (bars_seen - entry_bar) >= InpMaxHoldBars)
         trade.PositionClose(_Symbol);
      return;
     }

   // Flat: enter only on a genuine break of the lookback range.
   bool entered = false;
   if(break_up)
      entered = trade.Buy(InpLots, _Symbol);
   else if(break_down)
      entered = trade.Sell(InpLots, _Symbol);

   if(entered)
      entry_bar = bars_seen;
  }
//+------------------------------------------------------------------+
