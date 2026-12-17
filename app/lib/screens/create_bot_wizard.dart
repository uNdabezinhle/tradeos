import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../services/preferences_state.dart';
import '../theme/tokens.dart';
import '../widgets/market_picker.dart';
import '../widgets/preset_picker.dart';
import '../widgets/mode_badge.dart';
import 'strategy_builder_screen.dart';

const _defaultSymbol = {
  'paper': 'BTC/USDT',
  'binance': 'BTC/USDT',
  'binance_futures': 'BTC/USDT',
  'metatrader': 'EUR/USD',
  'luno': 'BTC/ZAR',
  'alpaca': 'SPY/USD',
  'ibkr': 'SPY/USD',
};

/// Venues where bots can sell short; leverage only on futures.
/// 1m/5m bots are scalpers: tight exits checked on the live price every
/// few seconds, a take-profit that must clear trading costs, and a max hold.
const _scalpIntervals = {'1m', '5m'};

/// Rough round-trip cost (fees + spread) per venue, mirrors the server check.
const _roundTripCostPct = {
  'paper': 0.2,
  'binance': 0.2,
  'binance_futures': 0.1,
  'luno': 0.2,
  'alpaca': 0.05,
  'ibkr': 0.05,
  'metatrader': 0.03,
};

const _shortVenues = {'paper', 'binance_futures', 'metatrader'};
const _leverageVenues = {'binance_futures', 'metatrader'};

/// Four steps: strategy → market → risk → mode (mode last by design).
class CreateBotWizard extends StatefulWidget {
  const CreateBotWizard({super.key, this.customStrategy, this.initialSetup});

  /// Preset-shaped setup to start from (e.g. the optimizer's best result):
  /// {name, strategy_key, strategy_params, interval, risk: {...}, allow_short}.
  final Map<String, dynamic>? initialSetup;

  /// A saved no-code strategy ({id, name, rules}) to start the bot from.
  final Map<String, dynamic>? customStrategy;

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
  bool allowShort = false;
  String leverage = '1';
  String maxHold = '';
  String trailing = '';
  bool newsPause = false;
  String newsMinutes = '60';
  Set<String> newsRegions = {'US', 'ZA'};
  String breakeven = '';
  // Take-profit ladder rows: [at %, sell %]
  List<List<String>> ladder = [];
  String? presetKey;
  String allocAmount = '1000';
  bool busy = false;
  String? error;

  @override
  void initState() {
    super.initState();
    final custom = widget.customStrategy;
    if (custom != null) {
      strategyKey = 'custom_rules';
      params = {'rules': custom['rules']};
      name = '${custom['name']}';
      allowShort = (custom['rules'] as Map?)?.containsKey('short_entry') == true;
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final setup = widget.initialSetup;
      if (setup != null) {
        _applyPreset(setup);
        setState(() => presetKey = null);
      } else if (widget.customStrategy == null) {
        _applyPreferences();
      }
      final p = context.read<PortfolioState>();
      if (p.strategies.isEmpty) p.refresh();
      p.loadPresets().catchError((_) => <Map<String, dynamic>>[]);
    });
  }

  /// New bots start from Settings → Trading preferences.
  void _applyPreferences() {
    final prefs = context.read<PreferencesState>();
    if (!prefs.loaded) return;
    setState(() {
      venue = prefs.defaultVenue;
      symbol = _defaultSymbol[venue] ?? symbol;
      interval = prefs.defaultInterval;
      allocAmount = prefs.defaultAllocation;
      if (prefs.defaultStopLoss.isNotEmpty) stopLoss = prefs.defaultStopLoss;
      takeProfit = prefs.defaultTakeProfit;
    });
  }

  void _applyPreset(Map<String, dynamic> p) {
    final risk = Map<String, dynamic>.from(p['risk'] as Map? ?? {});
    String str(dynamic v) => v == null ? '' : '$v';
    setState(() {
      presetKey = '${p['key']}';
      strategyKey = '${p['strategy_key']}';
      params = Map<String, dynamic>.from(p['strategy_params'] as Map? ?? {});
      interval = '${p['interval']}';
      maxPosition = str(risk['max_position_pct']);
      stopLoss = str(risk['stop_loss_pct']);
      takeProfit = str(risk['take_profit_pct']);
      maxDd = str(risk['max_drawdown_pct']);
      maxHold = str(risk['max_hold_minutes']);
      allowShort = p['allow_short'] == true;
      if (name.isEmpty) name = '${p['name']}';
      error = null;
    });
  }

  bool _strategySupportsShort(List<Map<String, dynamic>> strategies) {
    if (strategyKey == 'custom_rules') return true;
    final match = strategies.where((s) => s['key'] == strategyKey).toList();
    return match.isEmpty ? true : match.first['supports_short'] != false;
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
        if (widget.customStrategy != null) 'custom_strategy_id': '${widget.customStrategy!['id']}',
        'max_position_pct': maxPosition,
        'stop_loss_pct': stopLoss.isEmpty ? null : stopLoss,
        'take_profit_pct': takeProfit.isEmpty ? null : takeProfit,
        'max_drawdown_pct': maxDd,
        'execution_mode': mode,
        'allow_short': allowShort && _shortVenues.contains(venue),
        'leverage': _leverageVenues.contains(venue) ? leverage : '1',
        if (maxHold.trim().isNotEmpty) 'max_hold_minutes': int.tryParse(maxHold.trim()),
        if (trailing.trim().isNotEmpty) 'trailing_stop_pct': trailing.trim(),
        if (newsPause) 'news_pause_minutes': int.tryParse(newsMinutes.trim()) ?? 60,
        if (newsPause) 'news_pause_regions': newsRegions.toList(),
        if (breakeven.trim().isNotEmpty) 'breakeven_trigger_pct': breakeven.trim(),
        if (ladder.any((r) => r[0].trim().isNotEmpty && r[1].trim().isNotEmpty))
          'take_profit_ladder': [
            for (final r in ladder)
              if (r[0].trim().isNotEmpty && r[1].trim().isNotEmpty)
                {'at_pct': r[0].trim(), 'sell_pct': r[1].trim()},
          ],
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
          if (step == 0 && widget.customStrategy != null) ...[
            const Text('Strategy', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 18)),
            const SizedBox(height: 12),
            TextFormField(
              initialValue: name,
              decoration: const InputDecoration(labelText: 'Bot name'),
              onChanged: (v) => name = v,
            ),
            const SizedBox(height: 12),
            Card(
              child: ListTile(
                leading: const Icon(Icons.account_tree_outlined),
                title: Text('Custom: ${widget.customStrategy!['name']}'),
                subtitle: Text(
                  ((widget.customStrategy!['explain'] as Map?) ?? {})
                      .entries
                      .map((e) => '${e.key.toString().replaceAll('_', ' ')}: ${e.value}')
                      .join('\n'),
                  style: const TextStyle(fontSize: 12),
                ),
              ),
            ),
          ] else if (step == 0) ...[
            const Text('Strategy', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 18)),
            const SizedBox(height: 12),
            TextField(
              decoration: const InputDecoration(labelText: 'Bot name'),
              onChanged: (v) => name = v,
            ),
            const SizedBox(height: 8),
            OutlinedButton.icon(
              onPressed: () => Navigator.of(context).pushReplacement(
                MaterialPageRoute(builder: (_) => const StrategyLibraryScreen()),
              ),
              icon: const Icon(Icons.account_tree_outlined),
              label: const Text('Build your own strategy'),
            ),
            const SizedBox(height: 12),
            PresetPicker(
              selectedKey: presetKey,
              onSelected: _applyPreset,
            ),
            const SizedBox(height: 8),
            const Text('Or pick a strategy and tune it yourself',
                style: TextStyle(color: TradeosColors.textMuted, fontSize: 12)),
            const SizedBox(height: 8),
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
                      presetKey = null;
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
            if (strategyKey != null && strategyKey != 'custom_rules') ...[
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
                DropdownMenuItem(value: 'paper', child: Text('Paper (real prices, simulated fills)')),
                DropdownMenuItem(value: 'binance', child: Text('Binance spot (long only)')),
                DropdownMenuItem(
                    value: 'binance_futures', child: Text('Binance futures (long & short)')),
                DropdownMenuItem(
                    value: 'metatrader', child: Text('MetaTrader 4/5 (forex, gold, indices)')),
                DropdownMenuItem(value: 'luno', child: Text('Luno (ZAR pairs)')),
                DropdownMenuItem(value: 'alpaca', child: Text('Alpaca (US stocks & ETFs)')),
                DropdownMenuItem(value: 'ibkr', child: Text('IBKR (stocks, ETFs, forex)')),
              ],
              onChanged: (v) => setState(() {
                venue = v ?? 'paper';
                symbol = _defaultSymbol[venue] ?? 'BTC/USDT';
                if (!_shortVenues.contains(venue)) allowShort = false;
                if (!_leverageVenues.contains(venue)) leverage = '1';
              }),
            ),
            const SizedBox(height: 12),
            if (venue == 'metatrader')
              const Padding(
                padding: EdgeInsets.only(bottom: 8),
                child: Text(
                  'Prices come from your own MetaTrader account through MetaApi. '
                  'Connect it under Settings → Venue API keys first.',
                  style: TextStyle(fontSize: 11, color: TradeosColors.textMuted),
                ),
              ),
            MarketPickerField(
              venue: venue,
              symbol: symbol,
              onChanged: (v) => setState(() => symbol = v),
            ),
            if (_shortVenues.contains(venue)) ...[
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Allow short trades', style: TextStyle(fontSize: 14)),
                subtitle: Text(
                  _strategySupportsShort(strategies)
                      ? 'The bot can also profit from falling prices. A short loses money '
                          'as the price rises, with no ceiling — the stop-loss limits it.'
                      : 'This strategy only buys, so it can\'t trade short.',
                  style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted),
                ),
                value: allowShort && _strategySupportsShort(strategies),
                onChanged: _strategySupportsShort(strategies)
                    ? (v) => setState(() => allowShort = v)
                    : null,
              ),
            ],
            if (_leverageVenues.contains(venue)) ...[
              DropdownButtonFormField<String>(
                value: leverage,
                decoration: const InputDecoration(
                  labelText: 'Leverage',
                  helperText: 'Multiplies gains and losses. The bot exits well before liquidation.',
                ),
                items: const [
                  DropdownMenuItem(value: '1', child: Text('1x (no leverage)')),
                  DropdownMenuItem(value: '2', child: Text('2x')),
                  DropdownMenuItem(value: '3', child: Text('3x')),
                  DropdownMenuItem(value: '5', child: Text('5x')),
                ],
                onChanged: (v) => setState(() => leverage = v ?? '1'),
              ),
            ],
            const SizedBox(height: 12),
            DropdownButtonFormField<String>(
              value: interval,
              decoration: const InputDecoration(labelText: 'Interval'),
              items: const [
                DropdownMenuItem(value: '1m', child: Text('1 minute (scalping)')),
                DropdownMenuItem(value: '5m', child: Text('5 minutes (scalping)')),
                DropdownMenuItem(value: '15m', child: Text('15 minutes')),
                DropdownMenuItem(value: '1h', child: Text('1 hour')),
                DropdownMenuItem(value: '4h', child: Text('4 hours')),
                DropdownMenuItem(value: '1d', child: Text('1 day')),
              ],
              onChanged: (v) => setState(() {
                interval = v ?? '1h';
                if (_scalpIntervals.contains(interval)) {
                  // Scalping defaults: tight exits that still clear costs, short holds.
                  final floor = 2 * (_roundTripCostPct[venue] ?? 0.2);
                  if (takeProfit.isEmpty) takeProfit = (floor + 0.2).toStringAsFixed(2);
                  if (stopLoss == '5') stopLoss = '0.4';
                  if (maxHold.isEmpty) maxHold = interval == '1m' ? '15' : '60';
                  if (strategyKey == null || strategyKey == 'sma_crossover') {
                    strategyKey = 'ema_scalp';
                    params = {};
                  }
                }
              }),
            ),
            if (_scalpIntervals.contains(interval))
              const Padding(
                padding: EdgeInsets.only(top: 6),
                child: Text(
                  'Scalping: exits are checked on the live price every ~10 seconds. '
                  'Small wins are easily eaten by fees and spread, so the take-profit '
                  'must clear the venue\'s trading costs.',
                  style: TextStyle(fontSize: 11, color: TradeosColors.textMuted),
                ),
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
              decoration: InputDecoration(
                labelText: 'Stop-loss %',
                helperText: (allowShort || leverage != '1')
                    ? 'Required. At ${leverage}x keep it below '
                        '${(80 / (double.tryParse(leverage) ?? 1)).toStringAsFixed(1)}% '
                        'so it fires before the liquidation guard.'
                    : null,
              ),
              keyboardType: TextInputType.number,
              controller: TextEditingController(text: stopLoss),
              onChanged: (v) => stopLoss = v,
            ),
            const SizedBox(height: 12),
            TextField(
              decoration: InputDecoration(
                labelText: _scalpIntervals.contains(interval)
                    ? 'Take-profit % (required)'
                    : 'Take-profit % (optional)',
                helperText: _scalpIntervals.contains(interval)
                    ? 'At least ${(2 * (_roundTripCostPct[venue] ?? 0.2)).toStringAsFixed(2)}% '
                        'on this venue (2× fees and spread).'
                    : null,
              ),
              keyboardType: TextInputType.number,
              controller: TextEditingController(text: takeProfit),
              onChanged: (v) => takeProfit = v,
            ),
            const SizedBox(height: 12),
            TextField(
              decoration: InputDecoration(
                labelText: 'Max hold (minutes, optional)',
                helperText: _scalpIntervals.contains(interval)
                    ? 'Closes a scalp that hasn\'t hit its target in time.'
                    : 'Leave empty to hold until an exit signal.',
              ),
              keyboardType: TextInputType.number,
              controller: TextEditingController(text: maxHold),
              onChanged: (v) => maxHold = v,
            ),
            const SizedBox(height: 12),
            ExpansionTile(
              tilePadding: EdgeInsets.zero,
              title: const Text('Smarter exits (optional)', style: TextStyle(fontWeight: FontWeight.w600)),
              subtitle: const Text('Trailing stop, break-even stop, take profit in steps',
                  style: TextStyle(fontSize: 12, color: TradeosColors.textMuted)),
              children: [
                TextField(
                  decoration: const InputDecoration(
                    labelText: 'Trailing stop %',
                    helperText: 'Closes when price falls this far from its best level since entry.',
                  ),
                  keyboardType: TextInputType.number,
                  controller: TextEditingController(text: trailing),
                  onChanged: (v) => trailing = v,
                ),
                TextField(
                  decoration: const InputDecoration(
                    labelText: 'Move stop to entry after +% profit',
                    helperText: 'Once reached, a return to the entry price closes the trade.',
                  ),
                  keyboardType: TextInputType.number,
                  controller: TextEditingController(text: breakeven),
                  onChanged: (v) => breakeven = v,
                ),
                const SizedBox(height: 8),
                const Align(
                  alignment: Alignment.centerLeft,
                  child: Text('Take profit in steps (% of the opening size)', style: TextStyle(fontSize: 13)),
                ),
                for (var i = 0; i < ladder.length; i++)
                  Row(children: [
                    Expanded(
                      child: TextFormField(
                        key: ValueKey('ladder-at-$i-${ladder.length}'),
                        initialValue: ladder[i][0],
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(labelText: 'At +%', isDense: true),
                        onChanged: (v) => ladder[i][0] = v,
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: TextFormField(
                        key: ValueKey('ladder-sell-$i-${ladder.length}'),
                        initialValue: ladder[i][1],
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(labelText: 'Sell %', isDense: true),
                        onChanged: (v) => ladder[i][1] = v,
                      ),
                    ),
                    IconButton(
                      icon: const Icon(Icons.close, size: 18),
                      onPressed: () => setState(() => ladder.removeAt(i)),
                    ),
                  ]),
                if (ladder.length < 5)
                  Align(
                    alignment: Alignment.centerLeft,
                    child: TextButton.icon(
                      onPressed: () => setState(() => ladder.add(['', ''])),
                      icon: const Icon(Icons.add, size: 18),
                      label: const Text('Add step'),
                    ),
                  ),
              ],
            ),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Pause around big news'),
              subtitle: const Text(
                'No new trades around SARB and US Fed rate decisions and other high-impact releases. '
                'Open trades keep their exits.',
                style: TextStyle(fontSize: 12, color: TradeosColors.textMuted),
              ),
              value: newsPause,
              onChanged: (v) => setState(() => newsPause = v),
            ),
            if (newsPause) ...[
              Wrap(spacing: 8, children: [
                for (final r in const [('ZA', 'South Africa'), ('US', 'United States')])
                  FilterChip(
                    label: Text(r.$2),
                    selected: newsRegions.contains(r.$1),
                    onSelected: (v) => setState(() => v ? newsRegions.add(r.$1) : newsRegions.remove(r.$1)),
                  ),
              ]),
              TextField(
                decoration: const InputDecoration(labelText: 'Minutes before and after'),
                keyboardType: TextInputType.number,
                controller: TextEditingController(text: newsMinutes),
                onChanged: (v) => newsMinutes = v,
              ),
            ],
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
              'Every new bot trades the demo wallet first: real prices, simulated fills, '
              'no money at risk. It can move to your real account only after its demo '
              'record passes the graduation checks (time in demo, completed trades, '
              'profit after fees, drawdown, beating buy-and-hold) and you approve it.',
              style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
            ),
            const SizedBox(height: 12),
            _modeTile('shadow', 'Demo — real prices, simulated fills (recommended)'),
            _modeTile('simulated', 'Simulated — fully synthetic (backtest-style)'),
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
