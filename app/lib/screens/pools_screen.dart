import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import '../services/api_client.dart';
import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../widgets/market_picker.dart';
import '../widgets/preset_picker.dart';
import '../theme/format.dart';

String _msg(Object e) => e is ApiException ? e.message : e.toString();

/// Community pools: many members fund one bot and own units of it.
class PoolsTab extends StatefulWidget {
  const PoolsTab({super.key});

  @override
  State<PoolsTab> createState() => _PoolsTabState();
}

class _PoolsTabState extends State<PoolsTab> {
  Map<String, dynamic>? data;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await context.read<PortfolioState>().pools();
      if (mounted) {
        setState(() {
          data = d;
          error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => error = _msg(e));
    }
  }

  Future<void> _open(String id, {String? invite}) async {
    await Navigator.of(context).push(MaterialPageRoute(
        builder: (_) => PoolDetailScreen(poolId: id, invite: invite)));
    _load();
  }

  Future<void> _joinByCode() async {
    final code = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Join a society'),
        content: TextField(controller: code, decoration: const InputDecoration(labelText: 'Invite code')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Find')),
        ],
      ),
    );
    if (ok != true || code.text.trim().isEmpty || !mounted) return;
    try {
      final p = await context.read<PortfolioState>().poolByInvite(code.text.trim());
      await _open('${p['id']}', invite: code.text.trim());
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(const SnackBar(content: Text('No pool with that code.')));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final rows = ((data?['results'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(padding: const EdgeInsets.all(16), children: [
        Row(children: [
          Expanded(
            child: ElevatedButton.icon(
              onPressed: () async {
                final created = await Navigator.of(context)
                    .push<Map<String, dynamic>>(MaterialPageRoute(builder: (_) => const CreatePoolScreen()));
                if (created != null) _open('${created['id']}');
              },
              icon: const Icon(Icons.group_add_outlined),
              label: const Text('Start a pool'),
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: OutlinedButton.icon(
              onPressed: _joinByCode,
              icon: const Icon(Icons.vpn_key_outlined),
              label: const Text('Join with code'),
            ),
          ),
        ]),
        const SizedBox(height: 8),
        if (data != null)
          Text('${data!['disclaimer']}', style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
        if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss)),
        if (data != null && rows.isEmpty)
          const Padding(
            padding: EdgeInsets.all(24),
            child: Text('No pools yet. Start one with your society, or open one to the public.',
                style: TextStyle(color: TradeosColors.textMuted)),
          ),
        for (final p in rows)
          Card(
            child: ListTile(
              onTap: () => _open('${p['id']}'),
              title: Text('${p['name']}', style: const TextStyle(fontWeight: FontWeight.w700)),
              subtitle: Text(
                '${p['kind'] == 'society' ? 'Society' : 'Public'} · ${p['members_count']} members · '
                '${p['bot']['strategy_name']} · ${p['status']}'
                '${p['me'] != null ? '\nYour share ${p['me']['share_pct']}% · value ${fmtAmount(p['me']['value'])}' : ''}',
                style: const TextStyle(fontSize: 12),
              ),
              isThreeLine: p['me'] != null,
              trailing: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.end, children: [
                Text('${p['return_since_start_pct']}%',
                    style: tabular(TextStyle(
                        fontWeight: FontWeight.w700,
                        color: (double.tryParse('${p['return_since_start_pct']}') ?? 0) >= 0
                            ? TradeosColors.profit
                            : TradeosColors.loss))),
                Text(fmtAmount(p['equity']), style: tabular(const TextStyle(fontSize: 11, color: TradeosColors.textMuted))),
              ]),
            ),
          ),
      ]),
    );
  }
}

class PoolDetailScreen extends StatefulWidget {
  const PoolDetailScreen({super.key, required this.poolId, this.invite});

  final String poolId;
  final String? invite;

  @override
  State<PoolDetailScreen> createState() => _PoolDetailScreenState();
}

class _PoolDetailScreenState extends State<PoolDetailScreen> {
  Map<String, dynamic>? p;
  String? message;
  bool busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await context.read<PortfolioState>().pool(widget.poolId, invite: widget.invite);
      if (mounted) setState(() => p = d);
    } catch (e) {
      if (mounted) setState(() => message = _msg(e));
    }
  }

  Future<void> _run(Future<Map<String, dynamic>> Function() f, [String? done]) async {
    setState(() {
      busy = true;
      message = null;
    });
    try {
      final d = await f();
      if (mounted) {
        setState(() {
          if (d.containsKey('id')) p = d;
          message = done;
        });
      }
    } catch (e) {
      if (mounted) setState(() => message = _msg(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<String?> _ask(String title, String label, {String initial = '', String? help}) async {
    final c = TextEditingController(text: initial);
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(title),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          if (help != null) Text(help, style: const TextStyle(fontSize: 12)),
          TextField(controller: c, keyboardType: TextInputType.number, decoration: InputDecoration(labelText: label)),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('OK')),
        ],
      ),
    );
    return ok == true ? c.text.trim() : null;
  }

  PortfolioState get _ps => context.read<PortfolioState>();

  Future<void> _contribute() async {
    final amount = await _ask('Contribute', 'Amount (USDT)',
        initial: '${p!['min_contribution']}',
        help: 'Buys units at the value per unit at the next dealing (${p!['dealing']}). '
            'Demo money only.');
    if (amount == null) return;
    await _run(() => _ps.poolAction(widget.poolId, 'contribute',
        {'amount': amount, if (widget.invite != null) 'invite_code': widget.invite}));
  }

  Future<void> _withdraw() async {
    final units = await _ask('Withdraw', 'Units (or "all")',
        initial: 'all', help: 'Sold at the value per unit at the next dealing.');
    if (units == null) return;
    await _run(() => _ps.poolAction(widget.poolId, 'withdraw', {'units': units}));
  }

  Future<void> _propose() async {
    final kind = await showModalBottomSheet<String>(
      context: context,
      backgroundColor: TradeosColors.surface,
      builder: (ctx) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          for (final k in const {
            'pause': 'Pause trading',
            'resume': 'Resume trading',
            'change_risk': 'Change stop-loss',
            'change_fee': 'Change manager fee',
            'wind_up': 'Wind up and pay everyone out',
          }.entries)
            ListTile(title: Text(k.value), onTap: () => Navigator.pop(ctx, k.key)),
        ]),
      ),
    );
    if (kind == null) return;
    Map<String, dynamic> payload = {};
    if (kind == 'change_risk') {
      final v = await _ask('New stop-loss', 'Stop-loss %');
      if (v == null) return;
      payload = {'stop_loss_pct': v};
    } else if (kind == 'change_fee') {
      final v = await _ask('New manager fee', 'Performance fee %');
      if (v == null) return;
      payload = {'performance_fee_pct': v};
    }
    await _run(() => _ps.poolAction(widget.poolId, 'proposals', {'kind': kind, 'payload': payload}),
        'Vote opened. Your units count as yes.');
  }

  @override
  Widget build(BuildContext context) {
    final d = p;
    if (d == null) {
      return Scaffold(
        appBar: AppBar(title: const Text('Pool')),
        body: Center(child: message != null ? Text(message!) : const CircularProgressIndicator()),
      );
    }
    final me = d['me'] == null ? null : Map<String, dynamic>.from(d['me'] as Map);
    final history = ((d['nav_history'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    final proposals = ((d['proposals'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    final members = ((d['members'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    final isManager = d['is_manager'] == true;
    Widget kv(String k, String v) => Padding(
          padding: const EdgeInsets.symmetric(vertical: 3),
          child: Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
            Text(k, style: const TextStyle(color: TradeosColors.textMuted, fontSize: 13)),
            Text(v, style: tabular(const TextStyle(fontSize: 13, fontWeight: FontWeight.w600))),
          ]),
        );
    return Scaffold(
      appBar: AppBar(title: Text('${d['name']}')),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(padding: const EdgeInsets.all(16), children: [
          Text('${d['kind'] == 'society' ? 'Society' : 'Public pool'} · managed by ${d['manager']} · ${d['status']}',
              style: const TextStyle(color: TradeosColors.textMuted)),
          if ('${d['description']}'.isNotEmpty) ...[const SizedBox(height: 6), Text('${d['description']}')],
          const SizedBox(height: 12),
          Card(child: Padding(padding: const EdgeInsets.all(14), child: Column(children: [
            kv('Pool value', '${fmtAmount(d['equity'])} USDT'),
            kv('Value per unit', '${fmtPrice(d['live_nav_per_unit'])} (dealt at ${fmtPrice(d['nav_per_unit'])})'),
            kv('Since start', '${d['return_since_start_pct']}%'),
            kv('Members', '${d['members_count']} / ${d['max_members']}'),
            kv('Strategy', '${d['bot']['strategy_name']} · ${d['bot']['symbol']} · ${d['bot']['interval']}'),
            kv('Dealing', '${d['dealing']}'),
            kv('Manager fee', '${d['performance_fee_pct']}% of gains above the previous best'),
            kv('Loss limit', 'pauses at -${d['max_loss_pct']}% from peak'),
            kv('Votes pass with', 'more than ${d['vote_threshold_pct']}% of units'),
          ]))),
          if (history.length >= 2)
            SizedBox(
              height: 140,
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: LineChart(LineChartData(
                  gridData: const FlGridData(show: false),
                  titlesData: const FlTitlesData(show: false),
                  borderData: FlBorderData(show: false),
                  lineBarsData: [
                    LineChartBarData(
                      spots: [
                        for (var i = 0; i < history.length; i++)
                          FlSpot(i.toDouble(), double.tryParse('${history[i]['nav']}') ?? 0),
                      ],
                      dotData: const FlDotData(show: false),
                      color: TradeosColors.accent,
                      barWidth: 2,
                    ),
                  ],
                )),
              ),
            ),
          if (me != null)
            Card(
              color: TradeosColors.surfaceAlt,
              child: Padding(padding: const EdgeInsets.all(14), child: Column(children: [
                kv('Your units', '${me['units']} (${me['share_pct']}%)'),
                kv('Your value', '${fmtAmount(me['value'])} USDT'),
                kv('Contributed / withdrawn', '${me['contributed']} / ${me['withdrawn']}'),
                kv('Your profit', '${fmtAmount(me['profit'])} USDT'),
                for (final t in (me['pending'] as List).map((e) => Map<String, dynamic>.from(e as Map)))
                  Row(children: [
                    Expanded(
                      child: Text(
                        'Pending ${t['kind']} ${t['kind'] == 'contribute' ? t['amount'] : '${t['units']} units'}'
                        '${'${t['note']}'.isNotEmpty ? ' · ${t['note']}' : ''}',
                        style: const TextStyle(fontSize: 12, color: TradeosColors.warning),
                      ),
                    ),
                    TextButton(
                      onPressed: busy
                          ? null
                          : () => _run(() => _ps.poolAction(widget.poolId, 'cancel', {'transaction_id': t['id']})),
                      child: const Text('Cancel'),
                    ),
                  ]),
              ])),
            ),
          const SizedBox(height: 8),
          Wrap(spacing: 8, runSpacing: 8, children: [
            ElevatedButton(onPressed: busy || d['status'] != 'open' ? null : _contribute,
                child: Text(me == null ? 'Join & contribute' : 'Contribute')),
            if (me != null)
              OutlinedButton(onPressed: busy ? null : _withdraw, child: const Text('Withdraw')),
            if (me != null)
              OutlinedButton(onPressed: busy ? null : _propose, child: const Text('Propose a vote')),
            if (isManager) ...[
              OutlinedButton(
                onPressed: busy ? null : () => _run(() => _ps.poolAction(widget.poolId, 'deal'), 'Dealing done.'),
                child: const Text('Run dealing now'),
              ),
              OutlinedButton(
                onPressed: busy || d['status'] == 'paused'
                    ? null
                    : () => _run(() => _ps.poolAction(widget.poolId, 'pause'), 'Trading paused.'),
                child: const Text('Emergency pause'),
              ),
            ],
          ]),
          if (isManager && d['invite_code'] != null)
            ListTile(
              contentPadding: EdgeInsets.zero,
              leading: const Icon(Icons.vpn_key_outlined),
              title: Text('Invite code: ${d['invite_code']}'),
              subtitle: const Text('Share with people you want in the society'),
              trailing: IconButton(
                icon: const Icon(Icons.copy),
                onPressed: () => Clipboard.setData(ClipboardData(text: '${d['invite_code']}')),
              ),
            ),
          if (message != null) ...[
            const SizedBox(height: 8),
            Text(message!, style: const TextStyle(color: TradeosColors.warning)),
          ],
          if (proposals.isNotEmpty) ...[
            const SizedBox(height: 16),
            const Text('Votes', style: TextStyle(fontWeight: FontWeight.w700)),
            for (final v in proposals)
              Card(child: Padding(padding: const EdgeInsets.all(12), child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('${v['kind']} ${v['payload'] is Map && (v['payload'] as Map).isNotEmpty ? v['payload'] : ''}',
                      style: const TextStyle(fontWeight: FontWeight.w600)),
                  if ('${v['reason']}'.isNotEmpty) Text('${v['reason']}', style: const TextStyle(fontSize: 12)),
                  Text('Yes ${v['tally']['yes_pct']}% · No ${v['tally']['no_pct']}% of units · ${v['status']}',
                      style: tabular(const TextStyle(fontSize: 12, color: TradeosColors.textMuted))),
                  if (v['status'] == 'open' && me != null)
                    Row(children: [
                      TextButton(
                        onPressed: busy ? null : () => _run(() => _ps.votePool(widget.poolId, '${v['id']}', true)),
                        child: Text(v['my_vote'] == true ? 'Yes ✓' : 'Vote yes'),
                      ),
                      TextButton(
                        onPressed: busy ? null : () => _run(() => _ps.votePool(widget.poolId, '${v['id']}', false)),
                        child: Text(v['my_vote'] == false ? 'No ✓' : 'Vote no'),
                      ),
                    ]),
                ],
              ))),
          ],
          if (members.isNotEmpty) ...[
            const SizedBox(height: 16),
            const Text('Members', style: TextStyle(fontWeight: FontWeight.w700)),
            for (final m in members)
              ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                title: Text('${m['name']}${m['role'] == 'manager' ? ' (manager)' : ''}'),
                trailing: Text('${m['share_pct']}%', style: tabular(const TextStyle())),
              ),
          ],
          const SizedBox(height: 12),
          Text('${d['disclaimer']}', style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
        ]),
      ),
    );
  }
}

class CreatePoolScreen extends StatefulWidget {
  const CreatePoolScreen({super.key});

  @override
  State<CreatePoolScreen> createState() => _CreatePoolScreenState();
}

class _CreatePoolScreenState extends State<CreatePoolScreen> {
  final name = TextEditingController();
  final description = TextEditingController();
  final minContribution = TextEditingController(text: '100');
  final initial = TextEditingController(text: '500');
  String kind = 'society';
  String dealing = 'daily';
  String venue = 'paper';
  String symbol = 'BTC/USDT';
  String? presetKey = 'trend_follower';
  double fee = 10;
  double lossLimit = 20;
  bool busy = false;
  String? error;

  @override
  void initState() {
    super.initState();
    context.read<PortfolioState>().loadPresets().catchError((_) => <Map<String, dynamic>>[]);
  }

  Future<void> _create() async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final r = await context.read<PortfolioState>().createPool({
        'name': name.text.trim(),
        'description': description.text.trim(),
        'kind': kind,
        'dealing': dealing,
        'min_contribution': minContribution.text.trim(),
        'performance_fee_pct': fee.toStringAsFixed(0),
        'max_loss_pct': lossLimit.toStringAsFixed(0),
        'initial_contribution': initial.text.trim(),
        'bot': {'venue': venue, 'symbol': symbol, 'preset': presetKey},
      });
      if (mounted) Navigator.of(context).pop(r);
    } catch (e) {
      if (mounted) setState(() => error = _msg(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Start a pool')),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        const Text(
          'Members put money into one shared bot and own units of it. Everyone\'s share of the '
          'profit or loss matches their share of the units. Demo money only.',
          style: TextStyle(fontSize: 12, color: TradeosColors.textMuted),
        ),
        TextField(controller: name, decoration: const InputDecoration(labelText: 'Pool name')),
        TextField(controller: description, maxLines: 2, decoration: const InputDecoration(labelText: 'Purpose')),
        const SizedBox(height: 12),
        SegmentedButton<String>(
          segments: const [
            ButtonSegment(value: 'society', label: Text('Society (invite)')),
            ButtonSegment(value: 'public', label: Text('Public')),
          ],
          selected: {kind},
          onSelectionChanged: (s) => setState(() => kind = s.first),
        ),
        const SizedBox(height: 12),
        DropdownButtonFormField<String>(
          value: venue,
          decoration: const InputDecoration(labelText: 'Market'),
          items: const [
            DropdownMenuItem(value: 'paper', child: Text('Crypto (paper)')),
            DropdownMenuItem(value: 'binance', child: Text('Binance spot')),
            DropdownMenuItem(value: 'binance_futures', child: Text('Binance futures')),
            DropdownMenuItem(value: 'metatrader', child: Text('MetaTrader')),
          ],
          onChanged: (v) => setState(() {
            venue = v ?? 'paper';
            symbol = venue == 'metatrader' ? 'EUR/USD' : 'BTC/USDT';
          }),
        ),
        MarketPickerField(venue: venue, symbol: symbol, onChanged: (v) => setState(() => symbol = v)),
        const SizedBox(height: 12),
        PresetPicker(selectedKey: presetKey, onSelected: (p) => setState(() => presetKey = '${p['key']}')),
        DropdownButtonFormField<String>(
          value: dealing,
          decoration: const InputDecoration(
            labelText: 'Dealing (when money goes in and out)',
            helperText: 'Contributions and withdrawals are priced together at each dealing.',
          ),
          items: const [
            DropdownMenuItem(value: 'instant', child: Text('Instant')),
            DropdownMenuItem(value: 'daily', child: Text('Daily')),
            DropdownMenuItem(value: 'weekly', child: Text('Weekly')),
          ],
          onChanged: (v) => setState(() => dealing = v ?? 'daily'),
        ),
        TextField(controller: minContribution, keyboardType: TextInputType.number,
            decoration: const InputDecoration(labelText: 'Minimum contribution')),
        const SizedBox(height: 12),
        Text('Manager fee: ${fee.toStringAsFixed(0)}% of gains above the previous best'),
        Slider(value: fee, min: 0, max: 30, divisions: 30, onChanged: (v) => setState(() => fee = v)),
        Text('Loss limit: pause and vote at -${lossLimit.toStringAsFixed(0)}% from peak'),
        Slider(value: lossLimit, min: 5, max: 50, divisions: 45, onChanged: (v) => setState(() => lossLimit = v)),
        TextField(controller: initial, keyboardType: TextInputType.number,
            decoration: const InputDecoration(labelText: 'Your starting contribution')),
        if (error != null) Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Text(error!, style: const TextStyle(color: TradeosColors.loss)),
        ),
        const SizedBox(height: 16),
        ElevatedButton(onPressed: busy ? null : _create, child: const Text('Create pool')),
      ]),
    );
  }
}
