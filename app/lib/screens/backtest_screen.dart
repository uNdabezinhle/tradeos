import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../widgets/market_picker.dart';
import '../widgets/preset_picker.dart';
import '../widgets/mode_badge.dart';
import '../widgets/pnl_text.dart';
import 'optimizer_screen.dart';
import 'strategy_builder_screen.dart';
import '../theme/format.dart';

class BacktestScreen extends StatefulWidget {
  const BacktestScreen({super.key});

  @override
  State<BacktestScreen> createState() => _BacktestScreenState();
}

/// Shorter defaults than the live schema so the 300-bar synthetic series
/// produces trades. Other strategies use their server-side schema defaults.
const _backtestParamOverrides = <String, Map<String, dynamic>>{
  'sma_crossover': {'fast_period': 10, 'slow_period': 30},
  'rsi_mean_reversion': {'period': 14, 'oversold': 30, 'overbought': 70},
};

bool _twoWay(String venue) =>
    venue == 'paper' || venue == 'binance_futures' || venue == 'metatrader';

const _fallbackStrategies = <Map<String, dynamic>>[
  {'key': 'sma_crossover', 'display_name': 'SMA Crossover', 'param_schema': {}},
  {'key': 'rsi_mean_reversion', 'display_name': 'RSI Mean Reversion', 'param_schema': {}},
];

class _BacktestScreenState extends State<BacktestScreen> {
  String strategyKey = 'sma_crossover';
  String venue = 'paper';
  String symbol = 'BTC/USDT';
  bool realHistory = false;
  bool allowShort = false;
  String interval = '1h';
  Map<String, dynamic>? preset;
  bool busy = false;
  bool gridMode = false;
  bool walkMode = false;
  Map<String, dynamic>? result;
  Map<String, dynamic>? gridResult;
  Map<String, dynamic>? walkResult;
  String? error;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final p = context.read<PortfolioState>();
      if (p.strategies.isEmpty) p.refresh();
      p.loadPresets().catchError((_) => <Map<String, dynamic>>[]);
    });
  }

  List<Map<String, dynamic>> _strategies(BuildContext context) {
    final live = context.watch<PortfolioState>().strategies;
    return live.isEmpty ? _fallbackStrategies : live;
  }

  /// Preset risk settings override the scalping defaults below.
  Map<String, dynamic> _presetRisk() {
    final p = preset;
    if (p == null || p['strategy_key'] != strategyKey) return {};
    final r = Map<String, dynamic>.from(p['risk'] as Map? ?? {});
    return {
      for (final k in ['max_position_pct', 'stop_loss_pct', 'take_profit_pct', 'max_hold_minutes'])
        if (r[k] != null) k: r[k],
    };
  }

  Map<String, dynamic> _paramsFor(String key) {
    final p = preset;
    if (p != null && p['strategy_key'] == key) {
      return Map<String, dynamic>.from(p['strategy_params'] as Map? ?? {});
    }
    final override = _backtestParamOverrides[key];
    if (override != null) return Map<String, dynamic>.from(override);
    final match = context
        .read<PortfolioState>()
        .strategies
        .where((s) => s['key'] == key)
        .toList();
    if (match.isEmpty) return {};
    final schema = Map<String, dynamic>.from(match.first['param_schema'] as Map? ?? {});
    return {for (final e in schema.entries) e.key: (e.value as Map)['default']};
  }

  /// Symbol/venue fields shared by the backtest payloads. Real history is
  /// Binance candles (falls back to synthetic server-side if unreachable).
  Map<String, dynamic> _market() => {
        'symbol': symbol,
        'venue': realHistory && venue != 'binance_futures' ? 'binance' : venue,
        'use_synthetic': !realHistory,
        'allow_short': allowShort && _twoWay(venue),
        'interval': interval,
        // Scalping intervals test with scalping exits: tight TP/SL and a max hold.
        if (interval == '1m' || interval == '5m') ...{
          'take_profit_pct': '0.6',
          'stop_loss_pct': '0.4',
          'max_hold_minutes': interval == '1m' ? 15 : 60,
        },
        ..._presetRisk(),
      };

  Future<void> _run() async {
    setState(() {
      busy = true;
      error = null;
      result = null;
      gridResult = null;
      walkResult = null;
    });
    try {
      if (walkMode) {
        final data = await context.read<PortfolioState>().runWalkForward({
          'strategy_key': strategyKey,
          'strategy_params': _paramsFor(strategyKey),
          if (strategyKey == 'sma_crossover')
            'grid': {
              'fast_period': [5, 10, 20],
              'slow_period': [30, 50],
            },
          'allocation': '10000',
          ..._market(),
          'bars': 600,
          'folds': 4,
          'in_sample_pct': 70,
        });
        setState(() => walkResult = data);
      } else if (gridMode && strategyKey == 'sma_crossover') {
        final data = await context.read<PortfolioState>().runBacktestGrid({
          'strategy_key': strategyKey,
          'grid': {
            'fast_period': [5, 10],
            'slow_period': [20, 30],
          },
          'allocation': '10000',
          'symbol': symbol,
          'bars': 200,
        });
        setState(() => gridResult = data);
      } else {
        final data = await context.read<PortfolioState>().runBacktest({
          'strategy_key': strategyKey,
          'strategy_params': _paramsFor(strategyKey),
          'allocation': '10000',
          ..._market(),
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
    final strategies = _strategies(context);
    final keys = strategies.map((s) => s['key'].toString()).toList();
    if (!keys.contains(strategyKey) && keys.isNotEmpty) strategyKey = keys.first;

    return Scaffold(
      appBar: AppBar(
        title: const Text('Backtest'),
        actions: [
          IconButton(
            tooltip: 'Optimizer',
            onPressed: () => Navigator.of(context).push(
              MaterialPageRoute(builder: (_) => const OptimizerScreen()),
            ),
            icon: const Icon(Icons.tune),
          ),
          TextButton.icon(
            onPressed: () => Navigator.of(context).push(
              MaterialPageRoute(builder: (_) => const StrategyLibraryScreen()),
            ),
            icon: const Icon(Icons.account_tree_outlined),
            label: const Text('Strategy builder'),
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const Text(
            'Uses the same strategy and fill model as shadow mode. '
            'Results are simulated — not indicative of future performance.',
            style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
          ),
          const SizedBox(height: 16),
          PresetPicker(
            selectedKey: preset?['key']?.toString(),
            onSelected: busy
                ? (_) {}
                : (p) => setState(() {
                      preset = p;
                      strategyKey = '${p['strategy_key']}';
                      interval = '${p['interval']}';
                      allowShort = p['allow_short'] == true && _twoWay(venue);
                      gridMode = false;
                      result = null;
                      gridResult = null;
                      walkResult = null;
                    }),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            value: strategyKey,
            decoration: const InputDecoration(labelText: 'Strategy'),
            items: [
              for (final s in strategies)
                DropdownMenuItem(
                  value: s['key'].toString(),
                  child: Text(s['display_name']?.toString() ?? s['key'].toString()),
                ),
            ],
            onChanged: busy
                ? null
                : (v) => setState(() {
                      strategyKey = v ?? strategyKey;
                      preset = null;
                      if (strategyKey != 'sma_crossover') gridMode = false;
                    }),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            value: realHistory && venue != 'binance_futures' ? 'binance' : venue,
            decoration: const InputDecoration(labelText: 'Market'),
            items: const [
              DropdownMenuItem(value: 'paper', child: Text('Crypto (USDT)')),
              DropdownMenuItem(value: 'binance', child: Text('Crypto (USDT, Binance list)')),
              DropdownMenuItem(value: 'binance_futures', child: Text('Crypto futures (long & short)')),
              DropdownMenuItem(value: 'metatrader', child: Text('Forex, gold & indices (MT4/MT5)')),
              DropdownMenuItem(value: 'luno', child: Text('Crypto (ZAR)')),
              DropdownMenuItem(value: 'alpaca', child: Text('US stocks & ETFs')),
              DropdownMenuItem(value: 'ibkr', child: Text('Stocks, ETFs & forex')),
            ],
            onChanged: busy
                ? null
                : (v) => setState(() {
                      venue = v ?? 'paper';
                      symbol = const {
                            'luno': 'BTC/ZAR',
                            'alpaca': 'SPY/USD',
                            'ibkr': 'EUR/USD',
                            'metatrader': 'EUR/USD',
                          }[venue] ??
                          'BTC/USDT';
                      if (!symbol.endsWith('/USDT')) realHistory = false;
                      if (!_twoWay(venue)) allowShort = false;
                    }),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            value: interval,
            decoration: const InputDecoration(labelText: 'Candle interval'),
            items: const [
              DropdownMenuItem(value: '1m', child: Text('1 minute (scalping)')),
              DropdownMenuItem(value: '5m', child: Text('5 minutes (scalping)')),
              DropdownMenuItem(value: '15m', child: Text('15 minutes')),
              DropdownMenuItem(value: '1h', child: Text('1 hour')),
              DropdownMenuItem(value: '4h', child: Text('4 hours')),
              DropdownMenuItem(value: '1d', child: Text('1 day')),
            ],
            onChanged: busy ? null : (v) => setState(() => interval = v ?? '1h'),
          ),
          const SizedBox(height: 12),
          MarketPickerField(
            venue: realHistory && venue != 'binance_futures' ? 'binance' : venue,
            symbol: symbol,
            enabled: !busy,
            onChanged: (v) => setState(() => symbol = v),
          ),
          if (_twoWay(venue))
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Allow short trades', style: TextStyle(fontSize: 14)),
              subtitle: const Text(
                'Strategies that support it also sell short on bearish signals.',
                style: TextStyle(fontSize: 11, color: TradeosColors.textMuted),
              ),
              value: allowShort,
              onChanged: busy ? null : (v) => setState(() => allowShort = v),
            ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Real price history (Binance)', style: TextStyle(fontSize: 14)),
            subtitle: Text(
              symbol.endsWith('/USDT')
                  ? 'Uses recent Binance candles instead of a synthetic series.'
                  : 'Available for USDT pairs only — other markets use synthetic data.',
              style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted),
            ),
            value: realHistory,
            onChanged: busy || !symbol.endsWith('/USDT')
                ? null
                : (v) => setState(() => realHistory = v),
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Parameter grid (SMA only)', style: TextStyle(fontSize: 14)),
            subtitle: const Text(
              'Compares a small grid. Can overfit — not a forecast.',
              style: TextStyle(fontSize: 11, color: TradeosColors.textMuted),
            ),
            value: gridMode,
            onChanged: busy || strategyKey != 'sma_crossover'
                ? null
                : (v) => setState(() {
                      gridMode = v;
                      if (v) walkMode = false;
                      result = null;
                      gridResult = null;
                      walkResult = null;
                    }),
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Walk-forward validation', style: TextStyle(fontSize: 14)),
            subtitle: const Text(
              'Picks parameters on earlier data, then tests them on later data they never saw.',
              style: TextStyle(fontSize: 11, color: TradeosColors.textMuted),
            ),
            value: walkMode,
            onChanged: busy
                ? null
                : (v) => setState(() {
                      walkMode = v;
                      if (v) gridMode = false;
                      result = null;
                      gridResult = null;
                      walkResult = null;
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
                : Text(walkMode
                    ? 'Run walk-forward'
                    : gridMode
                        ? 'Run parameter grid'
                        : 'Run simulated backtest'),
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
          if (walkResult != null) ..._walkForwardView(walkResult!),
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
                    _row('Fees paid', fmtAmount(metrics?['fees_paid'])),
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

  List<Widget> _walkForwardView(Map<String, dynamic> data) {
    final summary = Map<String, dynamic>.from(data['summary'] as Map? ?? {});
    final folds = ((data['folds'] as List?) ?? [])
        .map((f) => Map<String, dynamic>.from(f as Map))
        .toList();
    double pct(dynamic v) => double.tryParse('${v ?? 0}') ?? 0;
    final verdict = summary['verdict']?.toString() ?? '';
    final verdictColor = switch (verdict) {
      'pass' => TradeosColors.profit,
      'warn' => TradeosColors.warning,
      _ => TradeosColors.loss,
    };
    final efficiency = summary['walk_forward_efficiency'];

    Widget sideBySide(String label, dynamic value) => Expanded(
          child: Column(
            children: [
              Text(label, style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12)),
              const SizedBox(height: 4),
              PnlText(pct(value), suffix: '%', style: const TextStyle(fontSize: 20)),
            ],
          ),
        );

    return [
      const SizedBox(height: 20),
      Row(
        children: [
          ModeBadge((data['mode'] ?? 'SIMULATED').toString()),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              data['overfitting_warning']?.toString() ?? '',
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
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('Average return per fold', style: TextStyle(fontWeight: FontWeight.w700)),
              const SizedBox(height: 12),
              Row(
                children: [
                  sideBySide('In-sample', summary['in_sample_mean_return_pct']),
                  const Icon(Icons.arrow_forward, color: TradeosColors.textMuted),
                  sideBySide('Out-of-sample', summary['out_of_sample_mean_return_pct']),
                ],
              ),
              const SizedBox(height: 8),
              _row('Out-of-sample compounded', '${summary['out_of_sample_compounded_return_pct']}%'),
              _row('Profitable out-of-sample folds',
                  '${summary['out_of_sample_positive_folds']} / ${folds.length}'),
              _row('Walk-forward efficiency', efficiency == null ? 'n/a' : '$efficiency'),
              _row('Different parameter sets chosen', '${summary['distinct_param_sets']}'),
              const SizedBox(height: 12),
              Text(
                summary['verdict_text']?.toString() ?? '',
                style: TextStyle(color: verdictColor, fontWeight: FontWeight.w600),
              ),
            ],
          ),
        ),
      ),
      const SizedBox(height: 12),
      for (final f in folds)
        Card(
          child: ListTile(
            title: Text('Fold ${f['fold']}', style: const TextStyle(fontSize: 14)),
            subtitle: Text(
              '${f['params']}',
              style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted),
            ),
            trailing: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                PnlText(
                  pct((f['in_sample'] as Map)['metrics']['total_return_pct']),
                  suffix: '%',
                  style: const TextStyle(fontSize: 13),
                ),
                const Padding(
                  padding: EdgeInsets.symmetric(horizontal: 6),
                  child: Icon(Icons.arrow_forward, size: 14, color: TradeosColors.textMuted),
                ),
                PnlText(
                  pct((f['out_of_sample'] as Map)['metrics']['total_return_pct']),
                  suffix: '%',
                  style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700),
                ),
              ],
            ),
          ),
        ),
    ];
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
