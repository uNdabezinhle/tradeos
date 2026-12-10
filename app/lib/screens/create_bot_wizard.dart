import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../widgets/market_picker.dart';
import '../widgets/mode_badge.dart';

const _defaultSymbol = {
  'paper': 'BTC/USDT',
  'binance': 'BTC/USDT',
  'luno': 'BTC/ZAR',
  'alpaca': 'SPY/USD',
  'ibkr': 'SPY/USD',
};

/// Four steps: strategy → market → risk → mode (mode last by design).
class CreateBotWizard extends StatefulWidget {
  const CreateBotWizard({super.key});

  @override
  State<CreateBotWizard> createState() => _CreateBotWizardState();
}

class _CreateBotWizardState extends State<CreateBotWizard> {
  int step = 0;
  String? strategyKey;
  Map<String, dynamic> params = {};
  String name = '';
  String venue = 'paper';
  String symbol = 'BTC/USDT';
  String interval = '1h';
  String maxPosition = '25';
  String stopLoss = '5';
  String takeProfit = '';
  String maxDd = '20';
  String mode = 'shadow';
  bool acknowledgeLive = false;
  String allocAmount = '1000';
  bool busy = false;
  String? error;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final p = context.read<PortfolioState>();
      if (p.strategies.isEmpty) p.refresh();
    });
  }

  Future<void> _submit() async {
    if (mode == 'live' && !acknowledgeLive) {
      setState(() => error = 'Live mode requires explicit risk acknowledgement.');
      return;
    }
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final portfolio = context.read<PortfolioState>();
      final body = <String, dynamic>{
        'name': name.isEmpty ? '$symbol $strategyKey' : name,
        'venue': venue,
        'symbol': symbol,
        'interval': interval,
        'strategy_key': strategyKey,
        'strategy_params': params,
        'max_position_pct': maxPosition,
        'stop_loss_pct': stopLoss.isEmpty ? null : stopLoss,
        'take_profit_pct': takeProfit.isEmpty ? null : takeProfit,
        'max_drawdown_pct': maxDd,
        'execution_mode': mode,
      };
      if (mode == 'live') body['acknowledge_live_risk'] = true;
      final bot = await portfolio.createBot(body);
      final id = bot['id'].toString();
      final amount = double.tryParse(allocAmount) ?? 0;
      if (amount > 0) {
        try {
          await portfolio.allocate(id, allocAmount);
        } catch (_) {
          // user may need to seed cash first
        }
      }
      if (mounted) Navigator.of(context).pop(bot);
    } catch (e) {
      setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final strategies = context.watch<PortfolioState>().strategies;
    return Scaffold(
      appBar: AppBar(
        title: Text('Create bot · step ${step + 1}/4'),
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (error != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Text(error!, style: const TextStyle(color: TradeosColors.loss)),
            ),
          if (step == 0) ...[
            const Text('Strategy', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 18)),
            const SizedBox(height: 12),
            TextField(
              decoration: const InputDecoration(labelText: 'Bot name'),
              onChanged: (v) => name = v,
            ),
            const SizedBox(height: 12),
            ...strategies.map((s) {
              final key = s['key'].toString();
              final selected = strategyKey == key;
              return Card(
                color: selected ? TradeosColors.surfaceAlt : null,
                child: ListTile(
                  title: Text(s['display_name']?.toString() ?? key),
                  subtitle: Text(key, style: const TextStyle(color: TradeosColors.textMuted)),
                  trailing: selected ? const Icon(Icons.check, color: TradeosColors.accent) : null,
                  onTap: () {
                    setState(() {
                      strategyKey = key;
                      final schema = Map<String, dynamic>.from(s['param_schema'] as Map? ?? {});
                      params = {
                        for (final e in schema.entries)
                          e.key: (e.value as Map)['default'],
                      };
                    });
                  },
                ),
              );
            }),
            if (strategyKey != null) ...[
              const SizedBox(height: 12),
              const Text('Parameters', style: TextStyle(fontWeight: FontWeight.w600)),
              ...params.entries.map(
                (e) => Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: TextField(
                    decoration: InputDecoration(labelText: e.key),
                    keyboardType: TextInputType.number,
                    controller: TextEditingController(text: '${e.value}')
                      ..selection = TextSelection.collapsed(offset: '${e.value}'.length),
                    onChanged: (v) {
                      final n = int.tryParse(v) ?? double.tryParse(v);
                      params[e.key] = n ?? v;
                    },
                  ),
                ),
              ),
            ],
          ],
          if (step == 1) ...[
            const Text('Market', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 18)),
            const SizedBox(height: 12),
            DropdownButtonFormField<String>(
              value: venue,
              decoration: const InputDecoration(labelText: 'Venue'),
              items: const [
                DropdownMenuItem(value: 'paper', child: Text('Paper (synthetic)')),
                DropdownMenuItem(value: 'binance', child: Text('Binance (shadow data)')),
                DropdownMenuItem(value: 'luno', child: Text('Luno (ZAR pairs)')),
                DropdownMenuItem(value: 'alpaca', child: Text('Alpaca (US stocks & ETFs)')),
                DropdownMenuItem(value: 'ibkr', child: Text('IBKR (stocks, ETFs, forex)')),
              ],
              onChanged: (v) => setState(() {
                venue = v ?? 'paper';
                symbol = _defaultSymbol[venue] ?? 'BTC/USDT';
              }),
            ),
            const SizedBox(height: 12),
            MarketPickerField(
              venue: venue,
              symbol: symbol,
              onChanged: (v) => setState(() => symbol = v),
            ),
            const SizedBox(height: 12),
            DropdownButtonFormField<String>(
              value: interval,
              decoration: const InputDecoration(labelText: 'Interval'),
              items: const [
                DropdownMenuItem(value: '15m', child: Text('15 minutes')),
                DropdownMenuItem(value: '1h', child: Text('1 hour')),
                DropdownMenuItem(value: '4h', child: Text('4 hours')),
                DropdownMenuItem(value: '1d', child: Text('1 day')),
              ],
              onChanged: (v) => setState(() => interval = v ?? '1h'),
            ),
            const SizedBox(height: 12),
            TextField(
              decoration: const InputDecoration(
                labelText: 'Allocate (USDT)',
                helperText: 'Moved from wallet when you create the bot',
              ),
              keyboardType: TextInputType.number,
              controller: TextEditingController(text: allocAmount),
              onChanged: (v) => allocAmount = v,
            ),
          ],
          if (step == 2) ...[
            const Text('Risk limits', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 18)),
            const SizedBox(height: 8),
            const Text(
              'Risk control sits outside the strategy and cannot be bypassed.',
              style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
            ),
            const SizedBox(height: 12),
            TextField(
              decoration: const InputDecoration(labelText: 'Max position % of allocation'),
              keyboardType: TextInputType.number,
              controller: TextEditingController(text: maxPosition),
              onChanged: (v) => maxPosition = v,
            ),
            const SizedBox(height: 12),
            TextField(
              decoration: const InputDecoration(labelText: 'Stop-loss %'),
              keyboardType: TextInputType.number,
              controller: TextEditingController(text: stopLoss),
              onChanged: (v) => stopLoss = v,
            ),
            const SizedBox(height: 12),
            TextField(
              decoration: const InputDecoration(labelText: 'Take-profit % (optional)'),
              keyboardType: TextInputType.number,
              controller: TextEditingController(text: takeProfit),
              onChanged: (v) => takeProfit = v,
            ),
            const SizedBox(height: 12),
            TextField(
              decoration: const InputDecoration(labelText: 'Max drawdown % (blocks new entries)'),
              keyboardType: TextInputType.number,
              controller: TextEditingController(text: maxDd),
              onChanged: (v) => maxDd = v,
            ),
          ],
          if (step == 3) ...[
            const Text('Execution mode', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 18)),
            const SizedBox(height: 8),
            const Text(
              'Risking money is the final conscious act. New bots default to shadow.',
              style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
            ),
            const SizedBox(height: 12),
            _modeTile('shadow', 'Shadow — real prices, synthetic fills, no money at risk'),
            _modeTile('simulated', 'Simulated — fully synthetic (backtest-style)'),
            _modeTile('live', 'Live — real orders (disabled in Phase 1)'),
            if (mode == 'live') ...[
              const SizedBox(height: 12),
              CheckboxListTile(
                value: acknowledgeLive,
                onChanged: (v) => setState(() => acknowledgeLive = v ?? false),
                title: const Text(
                  'I understand live trading can lose money and that TRADΞOS does not guarantee returns.',
                ),
                controlAffinity: ListTileControlAffinity.leading,
              ),
            ],
            const SizedBox(height: 12),
            Row(
              children: [
                const Text('Selected: '),
                ModeBadge(mode),
              ],
            ),
          ],
          const SizedBox(height: 24),
          Row(
            children: [
              if (step > 0)
                Expanded(
                  child: OutlinedButton(
                    onPressed: busy ? null : () => setState(() => step--),
                    child: const Text('Back'),
                  ),
                ),
              if (step > 0) const SizedBox(width: 12),
              Expanded(
                child: ElevatedButton(
                  onPressed: busy
                      ? null
                      : () {
                          if (step == 0 && strategyKey == null) {
                            setState(() => error = 'Pick a strategy');
                            return;
                          }
                          if (step < 3) {
                            setState(() {
                              error = null;
                              step++;
                            });
                          } else {
                            _submit();
                          }
                        },
                  child: busy
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : Text(step < 3 ? 'Continue' : 'Create bot'),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _modeTile(String value, String label) {
    return RadioListTile<String>(
      value: value,
      groupValue: mode,
      onChanged: (v) => setState(() => mode = v ?? 'shadow'),
      title: Text(label, style: const TextStyle(fontSize: 14)),
    );
  }
}
