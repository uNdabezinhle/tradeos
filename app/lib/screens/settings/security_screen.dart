import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import '../../services/auth_state.dart';
import '../../theme/tokens.dart';

/// Account & security for email/password accounts: two-factor, signed-in
/// devices and recent sign-ins. (TRADΞOS ID accounts use AccountScreen.)
class SecurityScreen extends StatefulWidget {
  const SecurityScreen({super.key});

  @override
  State<SecurityScreen> createState() => _SecurityScreenState();
}

class _SecurityScreenState extends State<SecurityScreen> {
  final _code = TextEditingController();
  String? totpUri;
  List<String>? recoveryCodes;
  bool busy = false;
  String? error;
  List<Map<String, dynamic>> devices = [];
  bool deviceTracked = true;
  List<Map<String, dynamic>> history = [];
  bool loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final api = context.read<AuthState>().api;
    try {
      final d = Map<String, dynamic>.from(await api.get('/api/v1/auth/devices/') as Map);
      final h = await api.get('/api/v1/auth/login-history/');
      if (!mounted) return;
      setState(() {
        devices = (d['sessions'] as List? ?? [])
            .map((e) => Map<String, dynamic>.from(e as Map))
            .toList();
        deviceTracked = d['current_tracked'] == true;
        history = (h as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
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

  Future<void> _run(Future<void> Function() action) async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await action();
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _enrol() => _run(() async {
        final data = await context.read<AuthState>().api.post('/api/v1/auth/totp/enrol/');
        setState(() => totpUri = data['provisioning_uri']?.toString());
      });

  Future<void> _confirm() => _run(() async {
        final auth = context.read<AuthState>();
        final data = await auth.api.post(
          '/api/v1/auth/totp/confirm/',
          body: {'code': _code.text.trim()},
        );
        final map = Map<String, dynamic>.from(data as Map);
        final codes = map.remove('recovery_codes');
        auth.setUser(map);
        setState(() {
          totpUri = null;
          recoveryCodes = codes is List ? codes.map((c) => '$c').toList() : null;
        });
      });

  Future<void> _signOutDevice(Map<String, dynamic> d) async {
    final current = d['current'] == true;
    final auth = context.read<AuthState>();
    await _run(() async {
      await auth.api.delete('/api/v1/auth/devices/${d['id']}/');
      if (current) {
        await auth.logout();
        return;
      }
      await _load();
    });
  }

  Future<void> _signOutOthers() => _run(() async {
        final data =
            await context.read<AuthState>().api.post('/api/v1/auth/devices/sign-out-others/');
        await _load();
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text('Signed out ${data['signed_out']} other device(s).')),
          );
        }
      });

  String _when(dynamic iso) {
    final t = DateTime.tryParse('${iso ?? ''}')?.toLocal();
    if (t == null) return '—';
    final ago = DateTime.now().difference(t);
    if (ago.inMinutes < 2) return 'just now';
    if (ago.inHours < 1) return '${ago.inMinutes} min ago';
    if (ago.inDays < 1) return '${ago.inHours} h ago';
    if (ago.inDays < 7) return '${ago.inDays} d ago';
    String two(int n) => n.toString().padLeft(2, '0');
    return '${t.year}-${two(t.month)}-${two(t.day)}';
  }

  @override
  Widget build(BuildContext context) {
    final user = context.watch<AuthState>().user ?? {};
    final totpOn = user['totp_enabled'] == true;
    const muted = TextStyle(color: TradeosColors.textMuted, fontSize: 12);

    return Scaffold(
      appBar: AppBar(title: const Text('Account & security')),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            if (error != null)
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: Text(error!, style: const TextStyle(color: TradeosColors.loss)),
              ),
            const Text('Two-factor sign-in', style: TextStyle(fontWeight: FontWeight.w700)),
            const SizedBox(height: 8),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(children: [
                      Icon(totpOn ? Icons.verified_user : Icons.gpp_maybe_outlined,
                          color: totpOn ? TradeosColors.profit : TradeosColors.warning),
                      const SizedBox(width: 8),
                      Text(totpOn ? 'On' : 'Off',
                          style: TextStyle(
                              fontWeight: FontWeight.w700,
                              color: totpOn ? TradeosColors.profit : TradeosColors.warning)),
                    ]),
                    const SizedBox(height: 8),
                    Text(
                      totpOn
                          ? 'Sign-ins need a code from your authenticator app. Keep your '
                              'recovery codes somewhere safe and offline.'
                          : 'Protects your account if your password leaks. Required before '
                              'live trading.',
                      style: muted,
                    ),
                    if (recoveryCodes != null) ...[
                      const SizedBox(height: 12),
                      const Text('Recovery codes: save these now, they won\'t be shown again',
                          style: TextStyle(fontWeight: FontWeight.w600)),
                      const SizedBox(height: 6),
                      SelectableText(recoveryCodes!.join('\n'),
                          style: const TextStyle(fontFamily: 'monospace')),
                      TextButton.icon(
                        onPressed: () => Clipboard.setData(
                            ClipboardData(text: recoveryCodes!.join('\n'))),
                        icon: const Icon(Icons.copy, size: 16),
                        label: const Text('Copy codes'),
                      ),
                    ],
                    if (!totpOn && totpUri == null) ...[
                      const SizedBox(height: 12),
                      FilledButton(
                        onPressed: busy ? null : _enrol,
                        child: const Text('Set up authenticator app'),
                      ),
                    ],
                    if (!totpOn && totpUri != null) ...[
                      const SizedBox(height: 12),
                      const Text(
                        '1. In your authenticator app, add an account using this setup link.\n'
                        '2. Enter the 6-digit code it shows.',
                        style: muted,
                      ),
                      const SizedBox(height: 8),
                      SelectableText(totpUri!,
                          style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
                      TextButton.icon(
                        onPressed: () => Clipboard.setData(ClipboardData(text: totpUri!)),
                        icon: const Icon(Icons.copy, size: 16),
                        label: const Text('Copy setup link'),
                      ),
                      TextField(
                        controller: _code,
                        keyboardType: TextInputType.number,
                        maxLength: 6,
                        decoration: const InputDecoration(labelText: '6-digit code'),
                      ),
                      FilledButton(
                        onPressed: busy ? null : _confirm,
                        child: const Text('Turn on two-factor'),
                      ),
                    ],
                  ],
                ),
              ),
            ),
            const SizedBox(height: 20),
            Row(children: [
              const Expanded(
                child: Text('Signed-in devices', style: TextStyle(fontWeight: FontWeight.w700)),
              ),
              if (devices.where((d) => d['current'] != true).isNotEmpty)
                TextButton(
                  onPressed: busy ? null : _signOutOthers,
                  child: const Text('Sign out all others'),
                ),
            ]),
            if (loading)
              const Padding(
                padding: EdgeInsets.all(16),
                child: Center(child: CircularProgressIndicator()),
              )
            else ...[
              if (!deviceTracked)
                const Padding(
                  padding: EdgeInsets.only(bottom: 8),
                  child: Text(
                    'This device signed in before device tracking existed, so it isn\'t '
                    'listed. Sign out and back in to see it here.',
                    style: muted,
                  ),
                ),
              Card(
                child: Column(
                  children: [
                    if (devices.isEmpty)
                      const ListTile(title: Text('No other devices.', style: muted)),
                    for (final d in devices)
                      ListTile(
                        leading: Icon(
                          '${d['device']}'.contains('iPhone') ||
                                  '${d['device']}'.contains('Android') ||
                                  '${d['device']}'.contains('app')
                              ? Icons.smartphone
                              : Icons.computer,
                        ),
                        title: Text('${d['device']}${d['current'] == true ? '  ·  This device' : ''}'),
                        subtitle: Text(
                          'Active ${_when(d['last_active_at'])}'
                          '${d['ip_address'] != null ? ' · ${d['ip_address']}' : ''}',
                          style: muted,
                        ),
                        trailing: TextButton(
                          onPressed: busy ? null : () => _signOutDevice(d),
                          child: const Text('Sign out'),
                        ),
                      ),
                  ],
                ),
              ),
              const SizedBox(height: 20),
              const Text('Recent sign-ins', style: TextStyle(fontWeight: FontWeight.w700)),
              const SizedBox(height: 4),
              const Text('If you don\'t recognise one, change your password and sign out all '
                  'other devices.', style: muted),
              const SizedBox(height: 8),
              Card(
                child: Column(
                  children: [
                    if (history.isEmpty)
                      const ListTile(title: Text('Nothing yet.', style: muted)),
                    for (final h in history)
                      ListTile(
                        dense: true,
                        leading: Icon(
                          h['success'] == true ? Icons.check_circle_outline : Icons.error_outline,
                          color: h['success'] == true ? TradeosColors.profit : TradeosColors.loss,
                          size: 20,
                        ),
                        title: Text(h['success'] == true
                            ? 'Signed in'
                            : (h['reason'] == '2fa_code_requested'
                                ? 'Asked for 2FA code'
                                : 'Failed sign-in')),
                        subtitle: Text(
                          '${h['device']}${h['ip_address'] != null ? ' · ${h['ip_address']}' : ''}',
                          style: muted,
                        ),
                        trailing: Text(_when(h['at']), style: muted),
                      ),
                  ],
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
