import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import 'bot_detail_screen.dart';
import '../theme/format.dart';

String _date(dynamic iso) {
  final s = '$iso'.replaceFirst('T', ' ');
  return s.length >= 16 ? s.substring(0, 16) : s;
}

/// Demo trading contests.
class ContestsTab extends StatefulWidget {
  const ContestsTab({super.key});

  @override
  State<ContestsTab> createState() => _ContestsTabState();
}

class _ContestsTabState extends State<ContestsTab> {
  List<Map<String, dynamic>> items = [];
  bool loading = true;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final raw = await context.read<PortfolioState>().api.get('/api/v1/competitions/');
      if (!mounted) return;
      setState(() {
        items = (raw as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
        loading = false;
        error = null;
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          error = e.toString();
          loading = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(padding: const EdgeInsets.all(16), children: [
        if (loading) const LinearProgressIndicator(),
        if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss)),
        const Text(
          'Simulated trading on live prices. Everyone starts with the same balance; no money is '
          'staked or won.',
          style: TextStyle(fontSize: 12, color: TradeosColors.textMuted),
        ),
        if (!loading && items.isEmpty)
          const Padding(
            padding: EdgeInsets.all(24),
            child: Text('No contests yet.', style: TextStyle(color: TradeosColors.textMuted)),
          ),
        for (final c in items)
          Card(
            child: ListTile(
              leading: Icon(
                c['phase'] == 'active'
                    ? Icons.emoji_events
                    : c['phase'] == 'upcoming'
                        ? Icons.schedule
                        : Icons.flag_outlined,
                color: c['phase'] == 'active' ? TradeosColors.profit : null,
              ),
              title: Text('${c['name']}'),
              subtitle: Text(
                '${c['phase']} · ${_date(c['starts_at'])} → ${_date(c['ends_at'])}\n'
                '${c['entries']} entrants${c['my_entry'] != null ? ' · you\'re in' : ''}',
                style: const TextStyle(fontSize: 12),
              ),
              isThreeLine: true,
              trailing: const Icon(Icons.chevron_right),
              onTap: () async {
                await Navigator.of(context).push(MaterialPageRoute(
                  builder: (_) => ContestDetailScreen(id: '${c['id']}'),
                ));
                await _load();
              },
            ),
          ),
      ]),
    );
  }
}

class ContestDetailScreen extends StatefulWidget {
  const ContestDetailScreen({super.key, required this.id});

  final String id;

  @override
  State<ContestDetailScreen> createState() => _ContestDetailScreenState();
}

class _ContestDetailScreenState extends State<ContestDetailScreen> {
  Map<String, dynamic>? c;
  List<Map<String, dynamic>> presets = [];
  String? error;
  bool busy = false;
  final _nick = TextEditingController();
  String? symbol;
  String presetKey = 'trend_follower';
  bool reveal = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _nick.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final p = context.read<PortfolioState>();
    try {
      final raw = await p.api.get('/api/v1/competitions/${widget.id}/');
      final pr = await p.loadPresets();
      if (!mounted) return;
      setState(() {
        c = Map<String, dynamic>.from(raw as Map);
        presets = pr.where((x) => x['strategy_key'] != 'tradingview').toList();
        final syms = (c!['symbols'] as List?) ?? [];
        symbol ??= syms.isNotEmpty ? '${syms.first}' : 'BTC/USDT';
        error = null;
      });
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    }
  }

  Future<void> _join() async {
    setState(() => busy = true);
    final messenger = ScaffoldMessenger.of(context);
    try {
      final raw = await context.read<PortfolioState>().api.post('/api/v1/competitions/${widget.id}/join/', body: {
        'nickname': _nick.text.trim(),
        'symbol': symbol,
        'preset': presetKey,
        'reveal_strategy': reveal,
      });
      if (mounted) setState(() => c = Map<String, dynamic>.from(raw as Map));
      messenger.showSnackBar(const SnackBar(content: Text('You\'re in. Your bot starts with the contest.')));
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _leave() async {
    final messenger = ScaffoldMessenger.of(context);
    try {
      await context.read<PortfolioState>().api.post('/api/v1/competitions/${widget.id}/leave/');
      await _load();
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    }
  }

  @override
  Widget build(BuildContext context) {
    final d = c;
    if (d == null) {
      return Scaffold(
        appBar: AppBar(title: const Text('Contest')),
        body: Center(child: error != null ? Text(error!) : const CircularProgressIndicator()),
      );
    }
    final mine = d['my_entry'] as Map?;
    final phase = '${d['phase']}';
    final rows = ((d['standings'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    final syms = ((d['symbols'] as List?) ?? []).map((e) => '$e').toList();
    return Scaffold(
      appBar: AppBar(title: Text('${d['name']}')),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(padding: const EdgeInsets.all(16), children: [
          if ('${d['description']}'.isNotEmpty) Text('${d['description']}'),
          const SizedBox(height: 8),
          Text(
            '$phase · ${_date(d['starts_at'])} → ${_date(d['ends_at'])}\n'
            'Start balance ${fmtAmount(d['starting_balance'])} USDT · ranked by '
            '${d['metric'] == 'calmar' ? 'return ÷ drawdown' : 'return'} · '
            'min ${d['min_trades']} trades to rank',
            style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted),
          ),
          const SizedBox(height: 12),
          if (mine != null)
            Card(
              child: ListTile(
                leading: const Icon(Icons.person_pin),
                title: Text('You: ${mine['nickname']}'
                    '${mine['final_rank'] != null ? ' · finished #${mine['final_rank']}' : ''}'),
                subtitle: const Text('Strategy and risk are locked for the contest.'),
                trailing: phase == 'upcoming'
                    ? TextButton(onPressed: _leave, child: const Text('Leave'))
                    : const Icon(Icons.chevron_right),
                onTap: () => Navigator.of(context).push(MaterialPageRoute(
                  builder: (_) => BotDetailScreen(botId: '${mine['bot_id']}'),
                )),
              ),
            )
          else if (phase != 'finished')
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Text('Enter', style: TextStyle(fontWeight: FontWeight.w700)),
                  TextField(controller: _nick, decoration: const InputDecoration(labelText: 'Nickname (shown publicly)')),
                  if (syms.isNotEmpty)
                    DropdownButtonFormField<String>(
                      value: syms.contains(symbol) ? symbol : syms.first,
                      decoration: const InputDecoration(labelText: 'Pair'),
                      items: [for (final s in syms) DropdownMenuItem(value: s, child: Text(s))],
                      onChanged: (v) => setState(() => symbol = v),
                    ),
                  DropdownButtonFormField<String>(
                    value: presets.any((p) => p['key'] == presetKey) ? presetKey : null,
                    isExpanded: true,
                    decoration: const InputDecoration(labelText: 'Strategy (preset)'),
                    items: [
                      for (final p in presets) DropdownMenuItem(value: '${p['key']}', child: Text('${p['name']}')),
                    ],
                    onChanged: (v) => setState(() => presetKey = v ?? presetKey),
                  ),
                  SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Show my strategy on the leaderboard'),
                    value: reveal,
                    onChanged: (v) => setState(() => reveal = v),
                  ),
                  FilledButton(onPressed: busy ? null : _join, child: const Text('Join contest')),
                ]),
              ),
            ),
          const SizedBox(height: 12),
          Text(phase == 'finished' ? 'Final standings' : 'Leaderboard',
              style: const TextStyle(fontWeight: FontWeight.w700)),
          if (rows.isEmpty)
            const Padding(
              padding: EdgeInsets.all(12),
              child: Text('No entrants yet.', style: TextStyle(color: TradeosColors.textMuted)),
            ),
          for (final r in rows)
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              leading: CircleAvatar(
                radius: 14,
                child: Text(r['rank'] == null ? '–' : '${r['rank']}', style: const TextStyle(fontSize: 12)),
              ),
              title: Text('${r['nickname']}${mine != null && r['nickname'] == mine['nickname'] ? ' (you)' : ''}'),
              subtitle: Text(
                '${r['symbol']} ${r['interval']}${r['strategy'] != null ? ' · ${r['strategy']}' : ''} · '
                '${r['trades']} trades · max DD ${r['max_drawdown_pct']}%'
                '${r['qualified'] == true ? '' : ' · needs more trades'}',
                style: const TextStyle(fontSize: 11),
              ),
              trailing: Text(
                '${r['return_pct']}%',
                style: tabular(TextStyle(
                  fontWeight: FontWeight.w700,
                  color: (double.tryParse('${r['return_pct']}') ?? 0) >= 0 ? TradeosColors.profit : TradeosColors.loss,
                )),
              ),
            ),
          const SizedBox(height: 8),
          Text('${d['note']}', style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
        ]),
      ),
    );
  }
}
