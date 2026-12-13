import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../widgets/market_picker.dart';
import '../theme/format.dart';

/// Quick condition templates for the add dialog.
const _kinds = {
  'price_above': 'Price closes above',
  'price_below': 'Price closes below',
  'cross_up': 'Price crosses above',
  'cross_down': 'Price crosses below',
  'rsi_below': 'RSI(14) below',
  'rsi_above': 'RSI(14) above',
  'ema_up': 'Price crosses above EMA',
  'ema_down': 'Price crosses below EMA',
};

Map<String, dynamic> _condition(String kind, num value) {
  const close = {'ind': 'close'};
  switch (kind) {
    case 'price_above':
      return {'left': close, 'op': '>', 'right': {'value': value}};
    case 'price_below':
      return {'left': close, 'op': '<', 'right': {'value': value}};
    case 'cross_up':
      return {'left': close, 'op': 'crosses_above', 'right': {'value': value}};
    case 'cross_down':
      return {'left': close, 'op': 'crosses_below', 'right': {'value': value}};
    case 'rsi_below':
      return {'left': {'ind': 'rsi', 'period': 14}, 'op': '<', 'right': {'value': value}};
    case 'rsi_above':
      return {'left': {'ind': 'rsi', 'period': 14}, 'op': '>', 'right': {'value': value}};
    case 'ema_up':
      return {'left': close, 'op': 'crosses_above', 'right': {'ind': 'ema', 'period': value.toInt()}};
    default:
      return {'left': close, 'op': 'crosses_below', 'right': {'ind': 'ema', 'period': value.toInt()}};
  }
}

/// Price and indicator alerts on any listed pair, without running a bot.
class WatchlistScreen extends StatefulWidget {
  const WatchlistScreen({super.key});

  @override
  State<WatchlistScreen> createState() => _WatchlistScreenState();
}

class _WatchlistScreenState extends State<WatchlistScreen> {
  List<Map<String, dynamic>> alerts = [];
  bool loading = true;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final raw = await context.read<PortfolioState>().api.get('/api/v1/watchlist/alerts/');
      if (!mounted) return;
      setState(() {
        alerts = (raw as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
        loading = false;
        error = null;
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          loading = false;
          error = e.toString();
        });
      }
    }
  }

  Future<void> _add() async {
    final created = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      builder: (_) => const _AddWatchSheet(),
    );
    if (created == true) await _load();
  }

  Future<void> _toggle(Map<String, dynamic> a, bool v) async {
    await context.read<PortfolioState>().api.patch('/api/v1/watchlist/alerts/${a['id']}/', body: {'active': v});
    await _load();
  }

  Future<void> _delete(Map<String, dynamic> a) async {
    await context.read<PortfolioState>().api.delete('/api/v1/watchlist/alerts/${a['id']}/');
    await _load();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Watchlist alerts')),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _add,
        icon: const Icon(Icons.add_alert_outlined),
        label: const Text('New alert'),
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(padding: const EdgeInsets.all(16), children: [
          if (loading) const LinearProgressIndicator(),
          if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss)),
          const Text(
            'Checked when each candle closes. Alerts arrive in your inbox and on the channels '
            'you chose in Alert settings.',
            style: TextStyle(fontSize: 12, color: TradeosColors.textMuted),
          ),
          if (!loading && alerts.isEmpty)
            const Padding(
              padding: EdgeInsets.all(24),
              child: Text('No alerts yet.', style: TextStyle(color: TradeosColors.textMuted)),
            ),
          for (final a in alerts)
            Card(
              child: ListTile(
                title: Text('${a['symbol']} · ${a['interval']}'),
                subtitle: Text(
                  '${a['description']}${a['repeat'] == true ? ' · repeats' : ' · once'}'
                  '${(a['note'] ?? '').toString().isEmpty ? '' : '\n${a['note']}'}'
                  '${(a['last_error'] ?? '').toString().isEmpty ? '' : '\n⚠ ${a['last_error']}'}',
                  style: const TextStyle(fontSize: 12),
                ),
                isThreeLine: (a['note'] ?? '').toString().isNotEmpty || (a['last_error'] ?? '').toString().isNotEmpty,
                trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                  Switch(value: a['active'] == true, onChanged: (v) => _toggle(a, v)),
                  IconButton(icon: const Icon(Icons.delete_outline), onPressed: () => _delete(a)),
                ]),
              ),
            ),
          const SizedBox(height: 80),
        ]),
      ),
    );
  }
}

class _AddWatchSheet extends StatefulWidget {
  const _AddWatchSheet();

  @override
  State<_AddWatchSheet> createState() => _AddWatchSheetState();
}

class _AddWatchSheetState extends State<_AddWatchSheet> {
  String venue = 'binance';
  String symbol = 'BTC/USDT';
  String interval = '1h';
  String kind = 'cross_up';
  bool repeat = false;
  final _value = TextEditingController();
  final _note = TextEditingController();
  String? preview;
  String? error;
  bool busy = false;

  @override
  void dispose() {
    _value.dispose();
    _note.dispose();
    super.dispose();
  }

  Map<String, dynamic>? _body() {
    final v = num.tryParse(_value.text.trim());
    if (v == null) {
      setState(() => error = 'Enter a number.');
      return null;
    }
    return {
      'venue': venue,
      'symbol': symbol,
      'interval': interval,
      'condition': _condition(kind, v),
      'repeat': repeat,
      'note': _note.text.trim(),
    };
  }

  Future<void> _check() async {
    final body = _body();
    if (body == null) return;
    try {
      final r = await context.read<PortfolioState>().api.post('/api/v1/watchlist/check/', body: body);
      final m = Map<String, dynamic>.from(r as Map);
      final values = (m['values'] as Map?)?.entries.map((e) => '${e.key} ${e.value}').join(', ') ?? '';
      setState(() {
        preview = 'Last close ${fmtPrice(m['last_close'])}${values.isEmpty ? '' : ' · $values'} · '
            '${m['met'] == true ? 'condition is true now' : 'not true now'}';
        error = null;
      });
    } catch (e) {
      setState(() => error = e.toString());
    }
  }

  Future<void> _save() async {
    final body = _body();
    if (body == null) return;
    setState(() => busy = true);
    try {
      await context.read<PortfolioState>().api.post('/api/v1/watchlist/alerts/', body: body);
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) {
        setState(() {
          error = e.toString();
          busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final emaKind = kind.startsWith('ema');
    final rsiKind = kind.startsWith('rsi');
    return Padding(
      padding: EdgeInsets.fromLTRB(16, 16, 16, MediaQuery.of(context).viewInsets.bottom + 16),
      child: SingleChildScrollView(
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('New watchlist alert', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 18)),
          DropdownButtonFormField<String>(
            value: venue,
            decoration: const InputDecoration(labelText: 'Venue'),
            items: const [
              DropdownMenuItem(value: 'binance', child: Text('Binance')),
              DropdownMenuItem(value: 'luno', child: Text('Luno')),
              DropdownMenuItem(value: 'alpaca', child: Text('Alpaca (US shares)')),
            ],
            onChanged: (v) => setState(() => venue = v ?? venue),
          ),
          MarketPickerField(venue: venue, symbol: symbol, onChanged: (s) => setState(() => symbol = s)),
          DropdownButtonFormField<String>(
            value: interval,
            decoration: const InputDecoration(labelText: 'Candle'),
            items: const [
              DropdownMenuItem(value: '5m', child: Text('5 minutes')),
              DropdownMenuItem(value: '15m', child: Text('15 minutes')),
              DropdownMenuItem(value: '1h', child: Text('1 hour')),
              DropdownMenuItem(value: '4h', child: Text('4 hours')),
              DropdownMenuItem(value: '1d', child: Text('1 day')),
            ],
            onChanged: (v) => setState(() => interval = v ?? interval),
          ),
          DropdownButtonFormField<String>(
            value: kind,
            decoration: const InputDecoration(labelText: 'When'),
            items: [for (final e in _kinds.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
            onChanged: (v) => setState(() => kind = v ?? kind),
          ),
          TextField(
            controller: _value,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: InputDecoration(labelText: emaKind ? 'EMA period' : rsiKind ? 'RSI level' : 'Price'),
          ),
          TextField(controller: _note, decoration: const InputDecoration(labelText: 'Note (optional)')),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Repeat'),
            subtitle: const Text('Off: alert once, then switch off', style: TextStyle(fontSize: 12)),
            value: repeat,
            onChanged: (v) => setState(() => repeat = v),
          ),
          if (preview != null) Text(preview!, style: const TextStyle(fontSize: 12)),
          if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss, fontSize: 12)),
          const SizedBox(height: 8),
          Row(children: [
            OutlinedButton(onPressed: busy ? null : _check, child: const Text('Check now')),
            const Spacer(),
            FilledButton(onPressed: busy ? null : _save, child: const Text('Create alert')),
          ]),
        ]),
      ),
    );
  }
}
