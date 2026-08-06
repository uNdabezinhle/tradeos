import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/auth_state.dart';
import '../theme/tokens.dart';

class SeatsScreen extends StatefulWidget {
  const SeatsScreen({super.key});

  @override
  State<SeatsScreen> createState() => _SeatsScreenState();
}

class _SeatsScreenState extends State<SeatsScreen> {
  Map<String, dynamic>? data;
  String? message;
  final _email = TextEditingController();
  bool loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _email.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => loading = true);
    try {
      final raw = await context.read<AuthState>().api.get('/api/v1/billing/seats/');
      setState(() {
        data = Map<String, dynamic>.from(raw as Map);
        loading = false;
        message = null;
      });
    } catch (e) {
      setState(() {
        message = e.toString();
        loading = false;
        data = null;
      });
    }
  }

  Future<void> _invite() async {
    try {
      await context.read<AuthState>().api.post(
        '/api/v1/billing/seats/',
        body: {'email': _email.text.trim()},
      );
      _email.clear();
      await _load();
    } catch (e) {
      setState(() => message = e.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    final members = (data?['members'] as List?) ?? [];
    return Scaffold(
      appBar: AppBar(title: const Text('Desk seats')),
      body: loading
          ? const Center(child: CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Semantics(
                  header: true,
                  child: Text(
                    data == null
                        ? 'Desk seats require the Desk subscription tier.'
                        : 'Seats ${data!['seats_used']}/${data!['seats_included']}',
                    style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16),
                  ),
                ),
                if (message != null) ...[
                  const SizedBox(height: 8),
                  Text(message!, style: const TextStyle(color: TradeosColors.warning, fontSize: 12)),
                ],
                if (data != null) ...[
                  const SizedBox(height: 12),
                  TextField(
                    controller: _email,
                    decoration: const InputDecoration(
                      labelText: 'Invite by email (existing account)',
                    ),
                    keyboardType: TextInputType.emailAddress,
                  ),
                  const SizedBox(height: 8),
                  ElevatedButton(
                    onPressed: _invite,
                    child: const Text('Send invite'),
                  ),
                  const SizedBox(height: 16),
                  ...members.map((raw) {
                    final m = Map<String, dynamic>.from(raw as Map);
                    return Semantics(
                      label: 'Member ${m['member_email']}, role ${m['role']}',
                      child: Card(
                        child: ListTile(
                          title: Text('${m['member_email']}'),
                          subtitle: Text(
                            '${m['role']} · ${m['accepted'] == true ? 'accepted' : 'pending'}',
                            style: const TextStyle(color: TradeosColors.textMuted),
                          ),
                        ),
                      ),
                    );
                  }),
                ],
              ],
            ),
    );
  }
}
