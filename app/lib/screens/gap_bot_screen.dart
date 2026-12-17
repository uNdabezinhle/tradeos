import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../theme/format.dart';

/// Demo-only bot that trades the Luno vs Binance gap with simulated rand.
class GapBotScreen extends StatefulWidget {
  const GapBotScreen({super.key, this.asset = 'BTC'});

  final String asset;

  @override
  State<GapBotScreen> createState() => _GapBotScreenState();
}

class _GapBotScreenState extends State<GapBotScreen> {
  late String asset = widget.asset;
  String direction = 'both';
  final size = TextEditingController(text: '50000');
  final minEdge = TextEditingController(text: '0.5');
  final fee = TextEditingController(text: '0.1');
  final transferFee = TextEditingController(text: '50');
  final minutes = TextEditingController(text: '30');
  int days = 30;
  Map<String, dynamic>? sim;
  List<Map<String, dynamic>> bots = [];
  bool busy = false;
  String? error;

  @override
  void initState() {
    super.initState();
    _loadBots();
  }

  @override
  void dispose() {
    for (final c in [size, minEdge, fee, transferFee, minutes]) {
      c.dispose();
    }
    super.dispose();
  }

  Map<String, dynamic> _params() => {
        'asset': asset,
        'direction': direction,
        'trade_size_zar': size.text.trim(),
        'min_edge_pct': minEdge.text.trim(),
        'fee_pct': fee.text.trim(),
        'transfer_fee_zar': transferFee.text.trim(),
        'transfer_minutes': int.tryParse(minutes.text.trim()) ?? 30,
      };

  Future<void> _loadBots() async {
    try {
      final raw = await context.read<PortfolioState>().api.get('/api/v1/premium/gap/bots/');
      if (mounted) setState(() => bots = (raw as List).map((e) => Map<String, dynamic>.from(e as Map)).toList());
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    }
  }

  Future<void> _simulate() async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final raw = await context
          .read<PortfolioState>()
          .api
          .post('/api/v1/premium/gap/simulate/', body: {..._params(), 'days': days});
      if (mounted) setState(() => sim = Map<String, dynamic>.from(raw as Map));
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _create() async {
    final messenger = ScaffoldMessenger.of(context);
    try {
      await context.read<PortfolioState>().api.post('/api/v1/premium/gap/bots/', body: _params());
      messenger.showSnackBar(const SnackBar(content: Text('Demo gap bot started. It acts on each 5-minute sample.')));
      await _loadBots();
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    }
  }

  Future<void> _toggle(Map<String, dynamic> b) async {
    await context.read<PortfolioState>().api.patch('/api/v1/premium/gap/bots/${b['id']}/', body: {'active': b['active'] != true});
    await _loadBots();
  }

  Future<void> _delete(Map<String, dynamic> b) async {
    await context.read<PortfolioState>().api.delete('/api/v1/premium/gap/bots/${b['id']}/');
    await _loadBots();
  }

  Widget _num(TextEditingController c, String label) => SizedBox(
        width: 150,
        child: TextField(
          controller: c,
          keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
          decoration: InputDecoration(labelText: label, isDense: true),
        ),
      );

  Widget _stats(Map<String, dynamic> r) => Text(
        '${r['cycles']} round trips · win rate ${r['win_rate_pct'] ?? '—'}% · '
        'P&L R${fmtAmount(r['pnl_zar'])} (${r['return_pct']}%) · avg expected edge ${r['avg_expected_edge_pct'] ?? '—'}%',
        style: tabular(const TextStyle(fontSize: 13)),
      );

  @override
  Widget build(BuildContext context) {
    final s = sim;
    return Scaffold(
      appBar: AppBar(title: const Text('Demo gap bot')),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        const Text(
          'Buys on the cheaper exchange, waits while the coins transfer (prices keep moving), then sells '
          'on the other. Simulated rand only: no real orders.',
          style: TextStyle(fontSize: 12, color: TradeosColors.textMuted),
        ),
        const SizedBox(height: 12),
        Row(children: [
          SegmentedButton<String>(
            showSelectedIcon: false,
            segments: const [ButtonSegment(value: 'BTC', label: Text('BTC')), ButtonSegment(value: 'ETH', label: Text('ETH'))],
            selected: {asset},
            onSelectionChanged: (v) => setState(() => asset = v.first),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: DropdownButton<String>(
              value: direction,
              isExpanded: true,
              items: const [
                DropdownMenuItem(value: 'both', child: Text('Either direction')),
                DropdownMenuItem(value: 'sell_luno', child: Text('Buy Binance → sell Luno')),
                DropdownMenuItem(value: 'sell_binance', child: Text('Buy Luno → sell Binance')),
              ],
              onChanged: (v) => setState(() => direction = v ?? direction),
            ),
          ),
        ]),
        Wrap(spacing: 12, runSpacing: 4, children: [
          _num(size, 'Trade size (R)'),
          _num(minEdge, 'Min net edge %'),
          _num(fee, 'Fee per trade %'),
          _num(transferFee, 'Transfer fee (R)'),
          _num(minutes, 'Transfer time (min)'),
        ]),
        const SizedBox(height: 12),
        Row(children: [
          DropdownButton<int>(
            value: days,
            items: const [
              DropdownMenuItem(value: 7, child: Text('Last 7 days')),
              DropdownMenuItem(value: 30, child: Text('Last 30 days')),
              DropdownMenuItem(value: 90, child: Text('Last 90 days')),
            ],
            onChanged: (v) => setState(() => days = v ?? 30),
          ),
          const Spacer(),
          OutlinedButton(onPressed: busy ? null : _simulate, child: const Text('Test on history')),
          const SizedBox(width: 8),
          FilledButton(onPressed: busy ? null : _create, child: const Text('Run as demo')),
        ]),
        if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss)),
        if (s != null)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('${s['samples']} samples over ${s['days']} days', style: const TextStyle(fontSize: 12)),
                _stats(s),
                const SizedBox(height: 4),
                Text('${s['note']}', style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
              ]),
            ),
          ),
        const SizedBox(height: 16),
        const Text('My demo gap bots', style: TextStyle(fontWeight: FontWeight.w700)),
        if (bots.isEmpty)
          const Text('None yet.', style: TextStyle(fontSize: 12, color: TradeosColors.textMuted)),
        for (final b in bots)
          Card(
            child: ListTile(
              title: Text('${b['name']} · ${b['asset']}'),
              subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                _stats(b),
                Text(
                  'Balance R${fmtAmount(b['balance_zar'])}'
                  '${b['in_transit'] != null ? ' · R${fmtAmount((b['in_transit'] as Map)['size_zar'])} in transit' : ''}',
                  style: const TextStyle(fontSize: 12),
                ),
              ]),
              trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                Switch(value: b['active'] == true, onChanged: (_) => _toggle(b)),
                IconButton(icon: const Icon(Icons.delete_outline), onPressed: () => _delete(b)),
              ]),
            ),
          ),
      ]),
    );
  }
}
