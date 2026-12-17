import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../services/auth_state.dart';
import '../../theme/tokens.dart';

const _venueNames = {
  'binance': 'Binance',
  'binance_futures': 'Binance Futures',
  'luno': 'Luno',
  'metatrader': 'MetaTrader (MetaApi)',
  'alpaca': 'Alpaca',
  'ibkr': 'Interactive Brokers',
};

/// Exchange API keys: list, test connection, replace, rename, delete, add.
class ApiKeysScreen extends StatefulWidget {
  const ApiKeysScreen({super.key});

  @override
  State<ApiKeysScreen> createState() => _ApiKeysScreenState();
}

class _ApiKeysScreenState extends State<ApiKeysScreen> {
  List<Map<String, dynamic>> keys = [];
  bool loading = true;
  String? testing;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final raw = await context.read<AuthState>().api.get('/api/v1/auth/credentials/');
      final list = raw is Map ? (raw['results'] as List? ?? []) : raw as List;
      if (!mounted) return;
      setState(() {
        keys = list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
        loading = false;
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

  void _toast(String t) =>
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(t)));

  Future<void> _test(Map<String, dynamic> k) async {
    setState(() => testing = '${k['id']}');
    try {
      final r = Map<String, dynamic>.from(
          await context.read<AuthState>().api.post('/api/v1/auth/credentials/${k['id']}/test/')
              as Map);
      await _load();
      if (!mounted) return;
      final warnings = (r['warnings'] as List? ?? []).map((w) => '$w').toList();
      await showDialog<void>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text(r['ok'] == true
              ? 'Connected'
              : r['ok'] == false
                  ? 'Connection failed'
                  : 'Not tested'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('${r['detail'] ?? ''}'),
              if (r['environment'] != null) ...[
                const SizedBox(height: 6),
                Text('Checked against ${r['environment']}.',
                    style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12)),
              ],
              for (final w in warnings) ...[
                const SizedBox(height: 10),
                Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Icon(Icons.warning_amber, color: TradeosColors.warning, size: 18),
                  const SizedBox(width: 6),
                  Expanded(child: Text(w)),
                ]),
              ],
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('OK')),
          ],
        ),
      );
    } catch (e) {
      _toast(e.toString());
    } finally {
      if (mounted) setState(() => testing = null);
    }
  }

  Future<void> _delete(Map<String, dynamic> k) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete this key?'),
        content: Text('${_venueNames[k['venue']] ?? k['venue']} · ${k['label']} '
            '(…${k['key_hint']}). TRADΞOS forgets it immediately. Also delete it on the '
            'exchange so it can\'t be used anywhere else.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: TradeosColors.loss),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    try {
      await context.read<AuthState>().api.delete('/api/v1/auth/credentials/${k['id']}/');
      await _load();
      _toast('Key deleted');
    } catch (e) {
      _toast(e.toString());
    }
  }

  Future<void> _edit({Map<String, dynamic>? existing}) async {
    final saved = await Navigator.of(context).push<bool>(
      MaterialPageRoute(builder: (_) => _KeyForm(existing: existing)),
    );
    if (saved == true) await _load();
  }

  Widget _status(Map<String, dynamic> k) {
    const small = TextStyle(fontSize: 12);
    if (k['can_withdraw'] == true) {
      return const Text('Can withdraw funds: replace this key',
          style: TextStyle(color: TradeosColors.loss, fontSize: 12, fontWeight: FontWeight.w600));
    }
    if (k['last_test_ok'] == false) {
      return Text('Last test failed: ${k['last_test_detail'] ?? ''}',
          style: small.copyWith(color: TradeosColors.loss), maxLines: 2,
          overflow: TextOverflow.ellipsis);
    }
    if (k['last_test_ok'] == true) {
      return Text('Connection OK${k['can_withdraw'] == false ? ' · withdrawals off' : ''}',
          style: small.copyWith(color: TradeosColors.profit));
    }
    return Text('Not tested yet', style: small.copyWith(color: TradeosColors.textMuted));
  }

  @override
  Widget build(BuildContext context) {
    const muted = TextStyle(color: TradeosColors.textMuted, fontSize: 12);
    return Scaffold(
      appBar: AppBar(title: const Text('Exchange API keys')),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _edit(),
        icon: const Icon(Icons.add),
        label: const Text('Add key'),
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
          children: [
            const Text(
              'Keys are encrypted on the server and only the last 4 characters are ever shown. '
              'Create keys with withdrawals turned off. TRADΞOS never needs to withdraw.',
              style: muted,
            ),
            if (error != null) ...[
              const SizedBox(height: 8),
              Text(error!, style: const TextStyle(color: TradeosColors.loss)),
            ],
            const SizedBox(height: 12),
            if (loading)
              const Center(child: Padding(
                padding: EdgeInsets.all(24), child: CircularProgressIndicator()))
            else if (keys.isEmpty)
              const Card(
                child: Padding(
                  padding: EdgeInsets.all(16),
                  child: Text('No keys yet. Paper bots don\'t need one; add a key when you '
                      'want bots to use your exchange account.', style: muted),
                ),
              ),
            for (final k in keys)
              Card(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(16, 12, 8, 8),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(children: [
                        Expanded(
                          child: Text(
                            '${_venueNames[k['venue']] ?? k['venue']} · ${k['label']}',
                            style: const TextStyle(fontWeight: FontWeight.w600),
                          ),
                        ),
                        Chip(
                          label: Text(k['is_read_only'] == true ? 'Read-only' : 'Can trade',
                              style: const TextStyle(fontSize: 11)),
                          visualDensity: VisualDensity.compact,
                        ),
                      ]),
                      Text('Key …${k['key_hint']}', style: muted),
                      const SizedBox(height: 4),
                      _status(k),
                      Row(children: [
                        TextButton.icon(
                          onPressed: testing != null ? null : () => _test(k),
                          icon: testing == '${k['id']}'
                              ? const SizedBox(
                                  width: 14, height: 14,
                                  child: CircularProgressIndicator(strokeWidth: 2))
                              : const Icon(Icons.wifi_tethering, size: 18),
                          label: const Text('Test'),
                        ),
                        TextButton.icon(
                          onPressed: () => _edit(existing: k),
                          icon: const Icon(Icons.edit_outlined, size: 18),
                          label: const Text('Edit'),
                        ),
                        const Spacer(),
                        IconButton(
                          tooltip: 'Delete',
                          onPressed: () => _delete(k),
                          icon: const Icon(Icons.delete_outline, color: TradeosColors.loss),
                        ),
                      ]),
                    ],
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

/// Add a key, or edit one: rename, change trading permission, replace key + secret.
class _KeyForm extends StatefulWidget {
  const _KeyForm({this.existing});
  final Map<String, dynamic>? existing;

  @override
  State<_KeyForm> createState() => _KeyFormState();
}

class _KeyFormState extends State<_KeyForm> {
  final _label = TextEditingController(text: 'main');
  final _key = TextEditingController();
  final _secret = TextEditingController();
  final _region = TextEditingController(text: 'new-york');
  final _suffix = TextEditingController();
  String venue = 'binance';
  bool allowTrading = false;
  bool busy = false;
  String? error;

  bool get editing => widget.existing != null;
  Map<String, Map<String, dynamic>> referrals = {};
  String disclosure = '';

  Future<void> _loadReferrals() async {
    try {
      final d = Map<String, dynamic>.from(
          await context.read<AuthState>().api.get('/api/v1/billing/referrals/') as Map);
      if (!mounted) return;
      setState(() {
        referrals = {
          for (final r in (d['links'] as List? ?? []))
            '${(r as Map)['venue']}': Map<String, dynamic>.from(r)
        };
        disclosure = '${d['disclosure'] ?? ''}';
      });
    } catch (_) {}
  }

  Future<void> _openReferral(Map<String, dynamic> r) async {
    final api = context.read<AuthState>().api;
    try {
      await api.post('/api/v1/billing/referrals/${r['venue']}/click/');
    } catch (_) {}
    final uri = Uri.tryParse('${r['url']}');
    if (uri != null) await launchUrl(uri, mode: LaunchMode.externalApplication);
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _loadReferrals());
    final e = widget.existing;
    if (e != null) {
      venue = '${e['venue']}';
      _label.text = '${e['label']}';
      allowTrading = e['is_read_only'] != true;
    }
  }

  @override
  void dispose() {
    for (final c in [_label, _key, _secret, _region, _suffix]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    final api = context.read<AuthState>().api;
    final replacing = _key.text.trim().isNotEmpty || _secret.text.trim().isNotEmpty;
    if (!editing && !replacing) {
      setState(() => error = 'Enter the key and secret.');
      return;
    }
    if (replacing && (_key.text.trim().isEmpty || _secret.text.trim().isEmpty)) {
      setState(() => error = 'Enter both the key and the secret.');
      return;
    }
    setState(() {
      busy = true;
      error = null;
    });
    try {
      if (editing) {
        await api.patch('/api/v1/auth/credentials/${widget.existing!['id']}/', body: {
          'label': _label.text.trim(),
          'is_read_only': !allowTrading,
          if (replacing) 'api_key': _key.text.trim(),
          if (replacing) 'api_secret': _secret.text.trim(),
        });
      } else {
        await api.post('/api/v1/auth/credentials/', body: {
          'venue': venue,
          'label': _label.text.trim().isEmpty ? 'main' : _label.text.trim(),
          'api_key': _key.text.trim(),
          'api_secret': _secret.text.trim(),
          'is_read_only': !allowTrading,
          if (venue == 'metatrader')
            'extra': {
              'region': _region.text.trim().isEmpty ? 'new-york' : _region.text.trim(),
              'symbol_suffix': _suffix.text.trim(),
            },
        });
      }
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    const muted = TextStyle(color: TradeosColors.textMuted, fontSize: 12);
    final mt = venue == 'metatrader';
    return Scaffold(
      appBar: AppBar(title: Text(editing ? 'Edit key' : 'Add key')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          DropdownButtonFormField<String>(
            value: venue,
            decoration: const InputDecoration(labelText: 'Exchange'),
            items: [
              for (final e in _venueNames.entries)
                DropdownMenuItem(value: e.key, child: Text(e.value)),
            ],
            onChanged: editing ? null : (v) => setState(() => venue = v ?? 'binance'),
          ),
          if (!editing && referrals[venue == 'binance_futures' ? 'binance' : venue] != null)
            Builder(builder: (_) {
              final r = referrals[venue == 'binance_futures' ? 'binance' : venue]!;
              return Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  TextButton.icon(
                    style: TextButton.styleFrom(padding: EdgeInsets.zero),
                    onPressed: () => _openReferral(r),
                    icon: const Icon(Icons.open_in_new, size: 16),
                    label: Text('No ${r['name']} account yet? Open one'),
                  ),
                  Text(disclosure, style: const TextStyle(color: TradeosColors.textMuted, fontSize: 11)),
                ]),
              );
            }),
          if (mt && !editing)
            const Padding(
              padding: EdgeInsets.only(top: 8),
              child: Text(
                '1. Create a MetaApi account at metaapi.cloud and add your broker\'s MT4 or MT5 '
                'login there (a demo account is fine).\n'
                '2. Paste the MetaApi token and that account\'s ID below. Your broker password '
                'stays with MetaApi.',
                style: muted,
              ),
            ),
          const SizedBox(height: 12),
          TextField(controller: _label, decoration: const InputDecoration(labelText: 'Name')),
          const SizedBox(height: 12),
          if (editing)
            const Padding(
              padding: EdgeInsets.only(bottom: 8),
              child: Text('To replace the key, enter the new key and secret. Leave both empty '
                  'to keep the current one.', style: muted),
            ),
          TextField(
            controller: _key,
            autocorrect: false,
            decoration: InputDecoration(
                labelText: mt ? 'MetaApi token' : (editing ? 'New API key' : 'API key')),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _secret,
            autocorrect: false,
            obscureText: !mt,
            decoration: InputDecoration(
                labelText: mt
                    ? 'MetaApi account ID'
                    : (editing ? 'New API secret' : 'API secret')),
          ),
          if (mt && !editing) ...[
            const SizedBox(height: 12),
            TextField(
              controller: _region,
              decoration: const InputDecoration(
                  labelText: 'MetaApi region', helperText: 'e.g. new-york or london'),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _suffix,
              decoration: const InputDecoration(
                  labelText: 'Broker symbol suffix (optional)',
                  helperText: 'If your broker names EURUSD as EURUSD.m, enter .m'),
            ),
          ],
          const SizedBox(height: 8),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            value: allowTrading,
            onChanged: (v) => setState(() => allowTrading = v),
            title: const Text('Allow bots to trade with this key'),
            subtitle: const Text(
              'Off = read-only (balances and prices only). Never enable withdrawals on the '
              'exchange.',
              style: muted,
            ),
          ),
          if (error != null) ...[
            const SizedBox(height: 8),
            Text(error!, style: const TextStyle(color: TradeosColors.loss)),
          ],
          const SizedBox(height: 16),
          FilledButton(
            onPressed: busy ? null : _save,
            child: Text(busy ? 'Saving…' : (editing ? 'Save changes' : 'Save key')),
          ),
        ],
      ),
    );
  }
}
