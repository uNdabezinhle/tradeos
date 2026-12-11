import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import 'create_bot_wizard.dart';

const _verdictCopy = {
  'robust': ('Looks robust', Icons.verified_outlined),
  'fragile': ('Fragile', Icons.warning_amber_outlined),
  'likely_overfit': ('Likely overfit', Icons.dangerous_outlined),
  'no_viable': ('Nothing passed', Icons.block),
};

/// Parameter search with overfitting checks.
class OptimizerScreen extends StatefulWidget {
  const OptimizerScreen({super.key});

  @override
  State<OptimizerScreen> createState() => _OptimizerScreenState();
}

class _OptimizerScreenState extends State<OptimizerScreen> {
  String strategyKey = 'sma_crossover';
  String symbol = 'BTC/USDT';
  String interval = '1h';
  String objective = 'calmar';
  bool includeRisk = true;
  bool realHistory = true;
  double trials = 60;
  String minTrades = '10';
  String maxDd = '';
  bool busy = false;
  String? error;
  Map<String, dynamic>? result;

  Future<void> _run() async {
    setState(() {
      busy = true;
      error = null;
      result = null;
    });
    try {
      final r = await context.read<PortfolioState>().runOptimizer({
        'strategy_key': strategyKey,
        'symbol': symbol,
        'interval': interval,
        'venue': 'binance',
        'objective': objective,
        'include_risk': includeRisk,
        'trials': trials.round(),
        'bars': 1000,
        'use_synthetic': !realHistory,
        'min_trades': int.tryParse(minTrades) ?? 10,
        if (maxDd.trim().isNotEmpty) 'max_drawdown_pct': maxDd.trim(),
      });
      if (mounted) setState(() => result = r);
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void _useBest() {
    final best = Map<String, dynamic>.from((result?['best'] as Map?) ?? {});
    if (best.isEmpty) return;
    final risk = Map<String, dynamic>.from((best['risk'] as Map?) ?? {});
    Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => CreateBotWizard(initialSetup: {
        'key': 'optimized',
        'name': 'Optimised $strategyKey',
        'strategy_key': strategyKey,
        'strategy_params': best['params'],
        'interval': interval,
        'risk': {
          'max_position_pct': risk['max_position_pct'],
          'stop_loss_pct': risk['stop_loss_pct'],
          'take_profit_pct': risk['take_profit_pct'],
          'max_drawdown_pct': '20',
        },
        'allow_short': false,
      }),
    ));
  }

  String _fmtParams(Map p, Map risk) {
    final parts = [for (final e in p.entries) '${e.key}=${e.value}'];
    if (risk['stop_loss_pct'] != null) parts.add('SL ${risk['stop_loss_pct']}%');
    parts.add(risk['take_profit_pct'] == null ? 'no TP' : 'TP ${risk['take_profit_pct']}%');
    return parts.join(' · ');
  }

  @override
  Widget build(BuildContext context) {
    final strategies = context
        .watch<PortfolioState>()
        .strategies
        .where((s) => (s['param_schema'] as Map?)?.isNotEmpty == true)
        .toList();
    final r = result;
    final verdict = '${r?['verdict'] ?? ''}';
    final copy = _verdictCopy[verdict];
    final best = r?['best'] as Map?;
    final diag = Map<String, dynamic>.from((r?['diagnostics'] as Map?) ?? {});
    final wf = diag['walk_forward'] as Map?;
    final top = ((r?['top'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    final color = verdict == 'robust'
        ? TradeosColors.profit
        : verdict == 'fragile'
            ? TradeosColors.warning
            : TradeosColors.loss;

    return Scaffold(
      appBar: AppBar(title: const Text('Optimizer')),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        const Text(
          'Tries many settings, then checks whether the best one is real or just lucky '
          '(probability of overfitting, walk-forward, neighbouring settings).',
          style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
        ),
        const SizedBox(height: 12),
        DropdownButtonFormField<String>(
          value: strategies.any((s) => s['key'] == strategyKey) ? strategyKey : null,
          decoration: const InputDecoration(labelText: 'Strategy'),
          items: [
            for (final s in strategies)
              DropdownMenuItem(value: '${s['key']}', child: Text('${s['display_name'] ?? s['key']}')),
          ],
          onChanged: (v) => setState(() => strategyKey = v ?? strategyKey),
        ),
        Row(children: [
          Expanded(
            child: TextFormField(
              initialValue: symbol,
              decoration: const InputDecoration(labelText: 'Pair'),
              onChanged: (v) => symbol = v.trim().toUpperCase(),
            ),
          ),
          const SizedBox(width: 12),
          DropdownButton<String>(
            value: interval,
            items: const [
              DropdownMenuItem(value: '15m', child: Text('15m')),
              DropdownMenuItem(value: '1h', child: Text('1h')),
              DropdownMenuItem(value: '4h', child: Text('4h')),
              DropdownMenuItem(value: '1d', child: Text('1d')),
            ],
            onChanged: (v) => setState(() => interval = v ?? '1h'),
          ),
        ]),
        DropdownButtonFormField<String>(
          value: objective,
          decoration: const InputDecoration(labelText: 'Optimise for'),
          items: const [
            DropdownMenuItem(value: 'calmar', child: Text('Return ÷ drawdown (Calmar)')),
            DropdownMenuItem(value: 'total_return', child: Text('Total return')),
            DropdownMenuItem(value: 'sharpe', child: Text('Sharpe ratio')),
          ],
          onChanged: (v) => setState(() => objective = v ?? objective),
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Also search stop-loss and take-profit'),
          value: includeRisk,
          onChanged: (v) => setState(() => includeRisk = v),
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Real market history'),
          subtitle: const Text('Off = synthetic prices (good for trying the tool)', style: TextStyle(fontSize: 12)),
          value: realHistory,
          onChanged: (v) => setState(() => realHistory = v),
        ),
        Text('Combinations to try: ${trials.round()}'),
        Slider(value: trials, min: 10, max: 200, divisions: 19, onChanged: (v) => setState(() => trials = v)),
        Row(children: [
          Expanded(
            child: TextFormField(
              initialValue: minTrades,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(labelText: 'Min trades'),
              onChanged: (v) => minTrades = v,
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: TextFormField(
              initialValue: maxDd,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: const InputDecoration(labelText: 'Max drawdown % (optional)'),
              onChanged: (v) => maxDd = v,
            ),
          ),
        ]),
        const SizedBox(height: 12),
        FilledButton.icon(
          onPressed: busy ? null : _run,
          icon: busy
              ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
              : const Icon(Icons.tune),
          label: Text(busy ? 'Optimising…' : 'Run optimizer'),
        ),
        if (error != null)
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: Text(error!, style: const TextStyle(color: TradeosColors.loss)),
          ),
        if (r != null && copy != null) ...[
          const SizedBox(height: 16),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Icon(copy.$2, color: color),
                  const SizedBox(width: 8),
                  Text(copy.$1, style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800, color: color)),
                  const Spacer(),
                  Text('${r['tested']} tested · ${r['viable']} passed',
                      style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted)),
                ]),
                const SizedBox(height: 8),
                for (final reason in (r['verdict_reasons'] as List? ?? []))
                  Padding(
                    padding: const EdgeInsets.only(bottom: 4),
                    child: Text('• $reason', style: const TextStyle(fontSize: 13)),
                  ),
                if (wf != null)
                  Text(
                    'Walk-forward efficiency ${wf['efficiency'] ?? '—'} · same settings chosen in '
                    '${((wf['param_stability'] as num? ?? 0) * 100).round()}% of folds',
                    style: tabular(const TextStyle(fontSize: 12, color: TradeosColors.textMuted)),
                  ),
              ]),
            ),
          ),
          if (best != null)
            Card(
              child: ListTile(
                title: const Text('Best settings'),
                subtitle: Text(
                  '${_fmtParams(best['params'] as Map, best['risk'] as Map)}\n'
                  'Return ${(best['metrics'] as Map)['total_return_pct']}% · '
                  'max DD ${(best['metrics'] as Map)['max_drawdown_pct']}% · '
                  '${(best['metrics'] as Map)['trades']} trades',
                  style: tabular(const TextStyle(fontSize: 12)),
                ),
                isThreeLine: true,
                trailing: FilledButton(
                  onPressed: _useBest,
                  child: Text(verdict == 'robust' ? 'Use' : 'Use anyway'),
                ),
              ),
            ),
          if (r['baseline'] != null)
            Text(
              'Default settings: ${(((r['baseline'] as Map)['metrics']) as Map)['total_return_pct']}% return.',
              style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted),
            ),
          const SizedBox(height: 12),
          const Text('Top results', style: TextStyle(fontWeight: FontWeight.w700)),
          for (final row in top.take(10))
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              title: Text(_fmtParams(row['params'] as Map, row['risk'] as Map),
                  style: const TextStyle(fontSize: 12)),
              trailing: Text('${(row['metrics'] as Map)['total_return_pct']}%',
                  style: tabular(const TextStyle(fontWeight: FontWeight.w600))),
            ),
          const SizedBox(height: 8),
          Text('${r['disclaimer'] ?? ''}', style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
        ],
      ]),
    );
  }
}
