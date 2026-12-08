import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/api_client.dart';
import '../services/auth_state.dart';
import '../theme/tokens.dart';

/// In-app account management for TRADΞOS ID (Keycloak) users.
///
/// Profile, password and sessions go through `/api/v1/account/`. Adding an
/// authenticator or recovery codes runs a Keycloak action in the browser
/// (that's the only way Keycloak registers them), then this screen reloads.
class AccountScreen extends StatefulWidget {
  const AccountScreen({super.key});

  @override
  State<AccountScreen> createState() => _AccountScreenState();
}

class _AccountScreenState extends State<AccountScreen> {
  Map<String, dynamic>? profile;
  List<Map<String, dynamic>> sessions = [];
  bool loading = true;
  bool busy = false;
  String? error;

  final _first = TextEditingController();
  final _last = TextEditingController();

  ApiClient get _api => context.read<AuthState>().api;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _first.dispose();
    _last.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final p = Map<String, dynamic>.from(await _api.get('/api/v1/account/profile/') as Map);
      final s = ((await _api.get('/api/v1/account/sessions/')) as List)
          .map((e) => Map<String, dynamic>.from(e as Map))
          .toList();
      if (!mounted) return;
      setState(() {
        profile = p;
        sessions = s;
        _first.text = p['first_name']?.toString() ?? '';
        _last.text = p['last_name']?.toString() ?? '';
        loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        error = e.toString();
        loading = false;
      });
    }
  }

  Future<void> _run(Future<void> Function() action, {String? success}) async {
    setState(() => busy = true);
    try {
      await action();
      if (success != null && mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(success)));
      }
      await _load();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString())));
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<String?> _askPassword(String title, {String? confirmLabel}) {
    final ctrl = TextEditingController();
    return showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(title),
        content: TextField(
          controller: ctrl,
          obscureText: true,
          autofocus: true,
          decoration: const InputDecoration(labelText: 'Current password'),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, ctrl.text),
            child: Text(confirmLabel ?? 'Continue'),
          ),
        ],
      ),
    );
  }

  Future<void> _saveNames() => _run(
        () => _api.patch('/api/v1/account/profile/', body: {
          'first_name': _first.text.trim(),
          'last_name': _last.text.trim(),
        }),
        success: 'Profile updated',
      );

  Future<void> _changeEmail() async {
    final emailCtrl = TextEditingController(text: profile?['email']?.toString() ?? '');
    final pwCtrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Change email'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: emailCtrl,
              keyboardType: TextInputType.emailAddress,
              decoration: const InputDecoration(labelText: 'New email'),
            ),
            TextField(
              controller: pwCtrl,
              obscureText: true,
              decoration: const InputDecoration(labelText: 'Current password'),
            ),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
        ],
      ),
    );
    if (ok != true) return;
    await _run(
      () => _api.patch('/api/v1/account/profile/', body: {
        'email': emailCtrl.text.trim(),
        'current_password': pwCtrl.text,
      }),
      success: 'Email updated. Please verify the new address.',
    );
  }

  Future<void> _changePassword() async {
    final current = TextEditingController();
    final next = TextEditingController();
    final again = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Change password'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: current,
              obscureText: true,
              decoration: const InputDecoration(labelText: 'Current password'),
            ),
            TextField(
              controller: next,
              obscureText: true,
              decoration: const InputDecoration(
                labelText: 'New password',
                helperText: 'At least 12 characters, not your email',
              ),
            ),
            TextField(
              controller: again,
              obscureText: true,
              decoration: const InputDecoration(labelText: 'Repeat new password'),
            ),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Change')),
        ],
      ),
    );
    if (ok != true) return;
    if (next.text != again.text) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('New passwords do not match')),
        );
      }
      return;
    }
    await _run(
      () => _api.post('/api/v1/account/password/', body: {
        'current_password': current.text,
        'new_password': next.text,
      }),
      success: 'Password changed',
    );
  }

  Future<void> _enrol(String kcAction, String done) async {
    final auth = context.read<AuthState>();
    setState(() => busy = true);
    final ok = await auth.runAccountAction(kcAction);
    if (!mounted) return;
    setState(() => busy = false);
    if (ok) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(done)));
      await _load();
    }
  }

  Future<void> _removeOtp() async {
    final pw = await _askPassword('Remove two-factor?', confirmLabel: 'Remove');
    if (pw == null || pw.isEmpty) return;
    await _run(
      () => _api.post('/api/v1/account/mfa/otp/remove/', body: {'current_password': pw}),
      success: 'Two-factor removed',
    );
  }

  Future<void> _revoke(Map<String, dynamic> s) async {
    final isCurrent = s['current'] == true;
    await _run(() => _api.delete('/api/v1/account/sessions/${s['id']}/'),
        success: isCurrent ? null : 'Device signed out');
    if (isCurrent && mounted) await context.read<AuthState>().logout();
  }

  Future<void> _logoutAll() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Sign out everywhere?'),
        content: const Text('Every device, including this one, will need to sign in again.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Sign out')),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    final auth = context.read<AuthState>();
    try {
      await _api.post('/api/v1/account/sessions/logout-all/');
    } catch (_) {}
    await auth.logout();
    if (mounted) Navigator.of(context).popUntil((r) => r.isFirst);
  }

  Widget _section(String title) => Padding(
        padding: const EdgeInsets.only(top: 24, bottom: 8),
        child: Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
      );

  @override
  Widget build(BuildContext context) {
    final mfa = Map<String, dynamic>.from(profile?['mfa'] as Map? ?? {});
    final otpOn = mfa['otp'] == true;
    final codesOn = mfa['recovery_codes'] == true;

    return Scaffold(
      appBar: AppBar(title: const Text('Account & security')),
      body: loading
          ? const Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  if (busy) const LinearProgressIndicator(),
                  if (error != null)
                    Text(error!, style: const TextStyle(color: TradeosColors.loss)),
                  if (profile != null) ...[
                    _section('Profile'),
                    Card(
                      child: ListTile(
                        title: Text(profile!['email']?.toString() ?? ''),
                        subtitle: Text(
                          profile!['email_verified'] == true ? 'Verified' : 'Not verified yet',
                          style: TextStyle(
                            color: profile!['email_verified'] == true
                                ? TradeosColors.profit
                                : TradeosColors.warning,
                            fontSize: 12,
                          ),
                        ),
                        trailing: TextButton(
                          onPressed: busy ? null : _changeEmail,
                          child: const Text('Change'),
                        ),
                      ),
                    ),
                    TextField(
                      controller: _first,
                      decoration: const InputDecoration(labelText: 'First name'),
                    ),
                    TextField(
                      controller: _last,
                      decoration: const InputDecoration(labelText: 'Last name'),
                    ),
                    const SizedBox(height: 8),
                    Align(
                      alignment: Alignment.centerRight,
                      child: OutlinedButton(
                        onPressed: busy ? null : _saveNames,
                        child: const Text('Save name'),
                      ),
                    ),
                    _section('Password'),
                    OutlinedButton.icon(
                      onPressed: busy ? null : _changePassword,
                      icon: const Icon(Icons.password),
                      label: const Text('Change password'),
                    ),
                    _section('Two-factor authentication'),
                    const Text(
                      'Required before live trading can be enabled.',
                      style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
                    ),
                    const SizedBox(height: 8),
                    Card(
                      child: ListTile(
                        leading: Icon(
                          otpOn ? Icons.verified_user : Icons.shield_outlined,
                          color: otpOn ? TradeosColors.profit : TradeosColors.textMuted,
                        ),
                        title: const Text('Authenticator app'),
                        subtitle: Text(otpOn ? 'On' : 'Off'),
                        trailing: otpOn
                            ? TextButton(
                                onPressed: busy ? null : _removeOtp,
                                child: const Text('Remove'),
                              )
                            : FilledButton(
                                onPressed: busy
                                    ? null
                                    : () => _enrol('CONFIGURE_TOTP', 'Authenticator added'),
                                child: const Text('Set up'),
                              ),
                      ),
                    ),
                    if (otpOn)
                      Card(
                        child: ListTile(
                          leading: Icon(
                            Icons.key_outlined,
                            color: codesOn ? TradeosColors.profit : TradeosColors.textMuted,
                          ),
                          title: const Text('Recovery codes'),
                          subtitle: Text(
                            codesOn
                                ? 'Saved. Generate new ones if you lose them.'
                                : 'Backup codes in case you lose your phone',
                          ),
                          trailing: TextButton(
                            onPressed: busy
                                ? null
                                : () => _enrol(
                                      'CONFIGURE_RECOVERY_AUTHN_CODES',
                                      'Recovery codes saved',
                                    ),
                            child: Text(codesOn ? 'Regenerate' : 'Create'),
                          ),
                        ),
                      ),
                    _section('Signed-in devices'),
                    for (final s in sessions)
                      Card(
                        child: ListTile(
                          leading: Icon(
                            s['current'] == true ? Icons.phone_iphone : Icons.devices_other,
                          ),
                          title: Text(
                            '${s['ip_address'] ?? 'Unknown'}'
                            '${s['current'] == true ? '  · this device' : ''}',
                          ),
                          subtitle: Text(
                            'Last active ${s['last_access_at'] ?? '—'}',
                            style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted),
                          ),
                          trailing: TextButton(
                            onPressed: busy ? null : () => _revoke(s),
                            child: const Text('Sign out'),
                          ),
                        ),
                      ),
                    const SizedBox(height: 8),
                    OutlinedButton(
                      onPressed: busy ? null : _logoutAll,
                      style: OutlinedButton.styleFrom(foregroundColor: TradeosColors.loss),
                      child: const Text('Sign out everywhere'),
                    ),
                  ],
                ],
              ),
            ),
    );
  }
}
