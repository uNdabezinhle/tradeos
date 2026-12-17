import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../services/preferences_state.dart';
import '../../theme/tokens.dart';

const _venues = {
  'paper': 'Paper (real prices, simulated fills)',
  'binance': 'Binance',
  'binance_futures': 'Binance Futures',
  'luno': 'Luno',
  'metatrader': 'MetaTrader 4/5',
  'alpaca': 'Alpaca',
};
const _intervals = ['1m', '5m', '15m', '1h', '4h', '1d'];

/// Display currency and the values new bots start with.
class TradingPreferencesScreen extends StatefulWidget {
  const TradingPreferencesScreen({super.key});

  @override
  State<TradingPreferencesScreen> createState() => _TradingPreferencesScreenState();
}

class _TradingPreferencesScreenState extends State<TradingPreferencesScreen> {
  final _alloc = TextEditingController();
  final _sl = TextEditingController();
  final _tp = TextEditingController();
  String currency = 'USDT';
  int decimals = 4;
  String venue = 'paper';
  String interval = '1h';
  bool busy = false;
  String? error;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      final prefs = context.read<PreferencesState>();
      if (!prefs.loaded) await prefs.load();
      if (!mounted) return;
      setState(() {
        currency = prefs.displayCurrency;
        decimals = prefs.decimals;
        venue = _venues.containsKey(prefs.defaultVenue) ? prefs.defaultVenue : 'paper';
        interval = _intervals.contains(prefs.defaultInterval) ? prefs.defaultInterval : '1h';
        _alloc.text = prefs.defaultAllocation;
        _sl.text = prefs.defaultStopLoss;
        _tp.text = prefs.defaultTakeProfit;
      });
    });
  }

  @override
  void dispose() {
    _alloc.dispose();
    _sl.dispose();
    _tp.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await context.read<PreferencesState>().save({
        'display_currency': currency,
        'decimals': decimals,
        'default_venue': venue,
        'default_interval': interval,
        'default_allocation': _alloc.text.trim(),
        'default_stop_loss_pct': _sl.text.trim().isEmpty ? null : _sl.text.trim(),
        'default_take_profit_pct': _tp.text.trim().isEmpty ? null : _tp.text.trim(),
      });
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(const SnackBar(content: Text('Preferences saved')));
      }
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final prefs = context.watch<PreferencesState>();
    const muted = TextStyle(color: TradeosColors.textMuted, fontSize: 12);
    final rate = prefs.usdtZar;

    return Scaffold(
      appBar: AppBar(title: const Text('Trading preferences')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const Text('Display', style: TextStyle(fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'USDT', label: Text('USDT only')),
              ButtonSegment(value: 'ZAR', label: Text('Also show ZAR')),
            ],
            selected: {currency},
            onSelectionChanged: (s) => setState(() => currency = s.first),
          ),
          const SizedBox(height: 6),
          Text(
            rate == null
                ? 'Shows a rand value next to your wallet cash and portfolio totals. '
                    'Uses the live USDT/ZAR rate from Luno.'
                : 'Shows a rand value next to your wallet cash and portfolio totals, at the '
                    'live rate (now R${rate.toStringAsFixed(2)} per USDT).',
            style: muted,
          ),
          const SizedBox(height: 20),
          const Text('Decimal places for prices and amounts', style: TextStyle(fontSize: 13)),
          const SizedBox(height: 8),
          SegmentedButton<int>(
            segments: const [
              ButtonSegment(value: 2, label: Text('2')),
              ButtonSegment(value: 4, label: Text('4')),
              ButtonSegment(value: 6, label: Text('6')),
              ButtonSegment(value: 8, label: Text('8')),
            ],
            selected: {decimals},
            onSelectionChanged: (s) => setState(() => decimals = s.first),
          ),
          const SizedBox(height: 6),
          Text(
            'Example: ${(89991.123456789).toStringAsFixed(decimals)}. Prices under 1 always '
            'keep at least 4 significant digits.',
            style: muted,
          ),
          const SizedBox(height: 24),
          const Text('New bots start with', style: TextStyle(fontWeight: FontWeight.w700)),
          const SizedBox(height: 4),
          const Text('You can still change everything in the bot wizard.', style: muted),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            value: venue,
            decoration: const InputDecoration(labelText: 'Exchange'),
            items: [
              for (final e in _venues.entries)
                DropdownMenuItem(value: e.key, child: Text(e.value)),
            ],
            onChanged: (v) => setState(() => venue = v ?? 'paper'),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            value: interval,
            decoration: const InputDecoration(labelText: 'Timeframe'),
            items: [
              for (final i in _intervals) DropdownMenuItem(value: i, child: Text(i)),
            ],
            onChanged: (v) => setState(() => interval = v ?? '1h'),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _alloc,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: const InputDecoration(labelText: 'Amount to allocate', suffixText: 'USDT'),
          ),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(
              child: TextField(
                controller: _sl,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(
                    labelText: 'Stop-loss', suffixText: '%', helperText: 'Empty = none'),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: TextField(
                controller: _tp,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(
                    labelText: 'Take-profit', suffixText: '%', helperText: 'Empty = none'),
              ),
            ),
          ]),
          if (error != null) ...[
            const SizedBox(height: 12),
            Text(error!, style: const TextStyle(color: TradeosColors.loss)),
          ],
          const SizedBox(height: 20),
          FilledButton(
            onPressed: busy ? null : _save,
            child: Text(busy ? 'Saving…' : 'Save'),
          ),
        ],
      ),
    );
  }
}
