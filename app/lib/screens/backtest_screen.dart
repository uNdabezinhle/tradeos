import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../widgets/mode_badge.dart';
import '../widgets/pnl_text.dart';

class BacktestScreen extends StatefulWidget {
  const BacktestScreen({super.key});

  @override
  State<BacktestScreen> createState() => _BacktestScreenState();
}

class _BacktestScreenState extends State<BacktestScreen> {
  String strategyKey = 'sma_crossover';
  bool busy = false;
  bool gridMode = false;
  Map<String, dynamic>? result;
  Map<String, dynamic>? gridResult;
  String? error;

  Future<void> _run() async {
    setState(() {
      busy = true;
      error = null;
      result = null;
      gridResult = null;
    });
    try {
      if (gridMode && strategyKey == 'sma_crossover') {
        final data = await context.read<PortfolioState>().runBacktestGrid({
          'strategy_key': strategyKey,
          'grid': {
            'fast_period': [5, 10],
            'slow_period': [20, 30],
          },
          'allocation': '10000',
          'bars': 200,
        });
        setState(() => gridResult = data);
      } else {
        final data = await context.read<PortfolioState>().runBacktest({
          'strategy_key': strategyKey,
          'strategy_params': strategyKey == 'sma_crossover'
              ? {'fast_period': 10, 'slow_period': 30}
              : {'period': 14, 'oversold': 30, 'overbought': 70},
          'symbol': 'BTC/USDT',
          'allocation': '10000',
          'use_synthetic': true,
          'bars': 300,
        });
        setState(() => result = data);
      }
    } catch (e) {
      setState(() => error = e.toString());
    } finally {
      setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final metrics = result?['metrics'] as Map<String, dynamic>?;
    final curve = (result?['equity_curve'] as List?)
            ?.map((e) => Map<String, dynamic>.from(e as Map))
            .toList() ??
        [];
    final ret = double.tryParse('${metrics?['total_return_pct'] ?? 0}') ?? 0;

    return Scaffold(
      appBar: AppBar(title: const Text('Backtest')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const Text(
            'Uses the same strategy and fill model as shadow mode. '
            'Results are simulated — not indicative of future performance.',
            style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
          ),
          const SizedBox(height: 16),
          DropdownButtonFormField<String>(
            value: strategyKey,
            decoration: const InputDecoration(labelText: 'Strategy'),
            items: const [
              DropdownMenuItem(value: 'sma_crossover', child: Text('SMA Crossover')),
              DropdownMenuItem(value: 'rsi_mean_reversion', child: Text('RSI Mean Reversion')),
            ],
            onChanged: busy ? null : (v) => setState(() => strategyKey = v ?? strategyKey),
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Parameter grid (SMA only)', style: TextStyle(fontSize: 14)),
            subtitle: const Text(
              'Compares a small grid. Can overfit — not a forecast.',
              style: TextStyle(fontSize: 11, color: TradeosColors.textMuted),
            ),
            value: gridMode,
            onChanged: busy
                ? null
                : (v) => setState(() {
                      gridMode = v;
                      result = null;
                      gridResult = null;
                    }),
          ),
          const SizedBox(height: 8),
          ElevatedButton(
            onPressed: busy ? null : _run,
            child: busy
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : Text(gridMode ? 'Run parameter grid' : 'Run simulated backtest'),
          ),
          if (error != null) ...[
            const SizedBox(height: 12),
            Text(error!, style: const TextStyle(color: TradeosColors.loss)),
          ],
          if (gridResult != null) ...[
            const SizedBox(height: 20),
            ModeBadge((gridResult!['mode'] ?? 'SIMULATED').toString()),
            const SizedBox(height: 8),
            Text(
              gridResult!['overfitting_warning']?.toString() ?? '',
              style: const TextStyle(color: TradeosColors.warning, fontSize: 12),
            ),
            const SizedBox(height: 12),
            ...((gridResult!['results'] as List?) ?? []).take(8).map((raw) {
              final r = Map<String, dynamic>.from(raw as Map);
              final m = Map<String, dynamic>.from(r['metrics'] as Map? ?? {});
              final ret = double.tryParse('${m['total_return_pct'] ?? 0}') ?? 0;
              return Card(
                child: ListTile(
                  title: Text('${r['params']}', style: const TextStyle(fontSize: 13)),
                  trailing: PnlText(ret, suffix: '%', style: const TextStyle(fontSize: 14)),
                  subtitle: Text(
                    'Sharpe ${m['sharpe']} · DD ${m['max_drawdown_pct']}% · trades ${m['trades']}',
                    style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted),
                  ),
                ),
              );
            }),
          ],
          if (result != null) ...[
            const SizedBox(height: 20),
            Row(
              children: [
                ModeBadge((result!['mode'] ?? 'SIMULATED').toString()),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    result!['disclaimer']?.toString() ?? '',
                    style: const TextStyle(color: TradeosColors.warning, fontSize: 11),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        const Text('Total return'),
                        PnlText(ret, suffix: '%'),
                      ],
                    ),
                    _row('Sharpe', '${metrics?['sharpe']}'),
                    _row('Max drawdown', '${metrics?['max_drawdown_pct']}%'),
                    _row('Win rate', '${metrics?['win_rate_pct']}%'),
                    _row('Trades', '${metrics?['trades']}'),
                    _row('Fees paid', '${metrics?['fees_paid']}'),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 16),
            const Text('Equity curve', style: TextStyle(fontWeight: FontWeight.w700)),
            const SizedBox(height: 8),
            SizedBox(
              height: 200,
              child: curve.length < 2
                  ? const SizedBox.shrink()
                  : LineChart(
                      LineChartData(
                        gridData: const FlGridData(show: false),
                        titlesData: const FlTitlesData(show: false),
                        borderData: FlBorderData(show: false),
                        lineBarsData: [
                          LineChartBarData(
                            spots: [
                              for (var i = 0; i < curve.length; i++)
                                FlSpot(
                                  i.toDouble(),
                                  double.tryParse('${curve[i]['equity']}') ?? 0,
                                ),
                            ],
                            isCurved: true,
                            color: TradeosColors.accent,
                            barWidth: 2,
                            dotData: const FlDotData(show: false),
                          ),
                        ],
                      ),
                    ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _row(String k, String v) {
    return Padding(
      padding: const EdgeInsets.only(top: 8),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(k, style: const TextStyle(color: TradeosColors.textMuted)),
          Text(v, style: tabular(const TextStyle(fontWeight: FontWeight.w600))),
        ],
      ),
    );
  }
}
