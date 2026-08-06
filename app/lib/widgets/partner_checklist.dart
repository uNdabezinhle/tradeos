import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/auth_state.dart';
import '../services/portfolio_state.dart';
import '../theme/tokens.dart';

/// Interactive first-run checklist for design partners.
class PartnerChecklist extends StatefulWidget {
  const PartnerChecklist({super.key});

  @override
  State<PartnerChecklist> createState() => _PartnerChecklistState();
}

class _PartnerChecklistState extends State<PartnerChecklist> {
  List<Map<String, dynamic>> items = [];
  List<String> warnings = [];
  bool loading = true;
  bool collapsed = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final auth = context.read<AuthState>();
    final portfolio = context.read<PortfolioState>();
    try {
      final raw = await auth.api.get('/api/v1/ops/demo-status/');
      final map = Map<String, dynamic>.from(raw as Map);
      final progress = map['checklist_progress'];
      final list = progress is List
          ? progress.map((e) => Map<String, dynamic>.from(e as Map)).toList()
          : (map['partner_checklist'] as List? ?? [])
              .map((e) => Map<String, dynamic>.from(e as Map))
              .toList();

      // Enrich with local portfolio truth
      final cash = double.tryParse(portfolio.availableCash) ?? 0;
      final hasBot = portfolio.bots.isNotEmpty;
      final hasAlloc = portfolio.bots.any(
        (b) => (double.tryParse('${b['allocation'] ?? 0}') ?? 0) > 0,
      );
      final hasStarted = portfolio.bots.any((b) => b['status'] != 'draft');

      for (final item in list) {
        final id = item['id']?.toString();
        if (id == 'seed_cash' && cash > 0) item['done'] = true;
        if (id == 'create_shadow_bot' && hasBot) item['done'] = true;
        if (id == 'allocate' && hasAlloc) item['done'] = true;
        if (id == 'start_bot' && hasStarted) item['done'] = true;
      }

      final warns = (map['warnings'] as List? ?? []).map((e) => e.toString()).toList();
      if (!mounted) return;
      setState(() {
        items = list;
        warnings = warns;
        loading = false;
        final allDone = list.every((e) => e['done'] == true);
        collapsed = allDone;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() => loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (loading) return const SizedBox.shrink();
    if (items.isEmpty && warnings.isEmpty) return const SizedBox.shrink();

    final doneCount = items.where((e) => e['done'] == true).length;

    return Card(
      color: TradeosColors.surfaceAlt,
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    collapsed
                        ? 'Partner checklist complete ($doneCount/${items.length})'
                        : 'Partner checklist ($doneCount/${items.length})',
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
                IconButton(
                  tooltip: collapsed ? 'Expand' : 'Collapse',
                  onPressed: () => setState(() => collapsed = !collapsed),
                  icon: Icon(collapsed ? Icons.expand_more : Icons.expand_less, size: 20),
                ),
              ],
            ),
            if (!collapsed) ...[
              const Text(
                'Shadow-first. No guaranteed returns. We never hold your funds.',
                style: TextStyle(color: TradeosColors.textMuted, fontSize: 11),
              ),
              const SizedBox(height: 10),
              ...items.map((item) {
                final done = item['done'] == true;
                return Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Icon(
                        done ? Icons.check_circle : Icons.radio_button_unchecked,
                        size: 18,
                        color: done ? TradeosColors.profit : TradeosColors.textMuted,
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              item['title']?.toString() ?? '',
                              style: TextStyle(
                                fontWeight: FontWeight.w600,
                                decoration: done ? TextDecoration.lineThrough : null,
                              ),
                            ),
                            Text(
                              item['hint']?.toString() ?? '',
                              style: const TextStyle(
                                color: TradeosColors.textMuted,
                                fontSize: 11,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                );
              }),
              if (warnings.isNotEmpty) ...[
                const Divider(height: 20),
                const Text('Environment warnings', style: TextStyle(fontWeight: FontWeight.w600)),
                const SizedBox(height: 6),
                ...warnings.map(
                  (w) => Padding(
                    padding: const EdgeInsets.only(bottom: 4),
                    child: Text(
                      w,
                      style: const TextStyle(color: TradeosColors.warning, fontSize: 11),
                    ),
                  ),
                ),
              ],
              Align(
                alignment: Alignment.centerRight,
                child: TextButton(
                  onPressed: _load,
                  child: const Text('Refresh checklist'),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
