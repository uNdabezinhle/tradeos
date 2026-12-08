import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/auth_state.dart';
import '../theme/tokens.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _email = TextEditingController();
  final _password = TextEditingController();
  final _totp = TextEditingController();
  final _name = TextEditingController();
  bool _register = false;
  bool _busy = false;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    _totp.dispose();
    _name.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final auth = context.read<AuthState>();
    setState(() => _busy = true);
    try {
      if (_register) {
        await auth.register(
          email: _email.text.trim(),
          password: _password.text,
          fullName: _name.text.trim(),
        );
      } else {
        await auth.login(
          email: _email.text.trim(),
          password: _password.text,
          totp: _totp.text.trim().isEmpty ? null : _totp.text.trim(),
        );
      }
    } catch (_) {
      // error surfaced via auth.error / needsTotp
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _keycloak({bool register = false}) async {
    setState(() => _busy = true);
    try {
      await context.read<AuthState>().loginWithKeycloak(register: register);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthState>();
    final showLegacy = auth.legacyAuthEnabled;
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 420),
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(24),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const SizedBox(height: 32),
                  Text(
                    'TRADΞOS',
                    style: Theme.of(context).textTheme.headlineMedium?.copyWith(
                          fontWeight: FontWeight.w800,
                          letterSpacing: 1.2,
                        ),
                  ),
                  const SizedBox(height: 8),
                  const Text(
                    'One wallet. Many bots. Many venues.',
                    style: TextStyle(color: TradeosColors.textMuted),
                  ),
                  const SizedBox(height: 8),
                  const Text(
                    'Shadow-first tooling. Not financial advice. Strategies can lose money.',
                    style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
                  ),
                  const SizedBox(height: 32),
                  if (auth.keycloakEnabled) ...[
                    ElevatedButton.icon(
                      onPressed: _busy ? null : () => _keycloak(),
                      icon: const Icon(Icons.verified_user_outlined),
                      label: const Text('Sign in with TRADΞOS ID'),
                    ),
                    const SizedBox(height: 8),
                    OutlinedButton(
                      onPressed: _busy ? null : () => _keycloak(register: true),
                      child: const Text('Create a TRADΞOS ID'),
                    ),
                    if (!showLegacy && auth.error != null) ...[
                      const SizedBox(height: 12),
                      Text(auth.error!, style: const TextStyle(color: TradeosColors.loss)),
                    ],
                    if (showLegacy) ...[
                      const SizedBox(height: 24),
                      const Row(
                        children: [
                          Expanded(child: Divider()),
                          Padding(
                            padding: EdgeInsets.symmetric(horizontal: 8),
                            child: Text(
                              'or existing email login',
                              style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
                            ),
                          ),
                          Expanded(child: Divider()),
                        ],
                      ),
                      const SizedBox(height: 16),
                    ],
                  ],
                  if (showLegacy && _register)
                    TextField(
                      controller: _name,
                      decoration: const InputDecoration(labelText: 'Full name'),
                    ),
                  if (showLegacy && _register) const SizedBox(height: 12),
                  if (showLegacy) ...[
                    TextField(
                      controller: _email,
                      keyboardType: TextInputType.emailAddress,
                      autocorrect: false,
                      decoration: const InputDecoration(labelText: 'Email'),
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      controller: _password,
                      obscureText: true,
                      decoration: const InputDecoration(labelText: 'Password'),
                    ),
                    if (auth.needsTotp) ...[
                      const SizedBox(height: 12),
                      TextField(
                        controller: _totp,
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(
                          labelText: 'Authenticator code',
                          helperText: 'Enter the 6-digit code from your app',
                        ),
                      ),
                    ],
                    if (auth.error != null) ...[
                      const SizedBox(height: 12),
                      Text(auth.error!, style: const TextStyle(color: TradeosColors.loss)),
                    ],
                    const SizedBox(height: 24),
                    ElevatedButton(
                      onPressed: _busy ? null : _submit,
                      child: _busy
                          ? const SizedBox(
                              height: 20,
                              width: 20,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : Text(_register ? 'Create account' : 'Sign in'),
                    ),
                    TextButton(
                      onPressed: _busy
                          ? null
                          : () => setState(() {
                                _register = !_register;
                                auth.needsTotp = false;
                                auth.error = null;
                              }),
                      child: Text(
                        _register ? 'Already have an account? Sign in' : 'New here? Register',
                        style: const TextStyle(color: TradeosColors.textMuted),
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
