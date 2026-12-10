import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';

/// Tappable field showing the selected trading pair. Opens a searchable sheet
/// of the venue's pairs, grouped by category, with live availability.
class MarketPickerField extends StatelessWidget {
  const MarketPickerField({
    super.key,
    required this.venue,
    required this.symbol,
    required this.onChanged,
    this.enabled = true,
  });

  final String venue;
  final String symbol;
  final ValueChanged<String> onChanged;
  final bool enabled;

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: enabled ? () => _open(context) : null,
      child: InputDecorator(
        decoration: const InputDecoration(
          labelText: 'Trading pair',
          suffixIcon: Icon(Icons.arrow_drop_down),
        ),
        child: Text(symbol, style: const TextStyle(fontWeight: FontWeight.w600)),
      ),
    );
  }

  Future<void> _open(BuildContext context) async {
    final picked = await showModalBottomSheet<String>(
      context: context,
      isScrollControlled: true,
      backgroundColor: TradeosColors.surface,
      builder: (_) => _MarketSheet(venue: venue, current: symbol),
    );
    if (picked != null && picked.isNotEmpty) onChanged(picked);
  }
}

class _MarketSheet extends StatefulWidget {
  const _MarketSheet({required this.venue, required this.current});

  final String venue;
  final String current;

  @override
  State<_MarketSheet> createState() => _MarketSheetState();
}

class _MarketSheetState extends State<_MarketSheet> {
  List<Map<String, dynamic>> markets = [];
  bool checked = false;
  bool loading = true;
  String? error;
  String query = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final data = await context.read<PortfolioState>().markets(widget.venue);
      setState(() {
        markets = ((data['markets'] as List?) ?? [])
            .map((e) => Map<String, dynamic>.from(e as Map))
            .toList();
        checked = data['checked'] == true;
        loading = false;
      });
    } catch (e) {
      setState(() {
        error = e.toString();
        loading = false;
      });
    }
  }

  List<Map<String, dynamic>> get _filtered {
    final q = query.trim().toUpperCase();
    if (q.isEmpty) return markets;
    return markets
        .where((m) =>
            '${m['symbol']}'.toUpperCase().contains(q) ||
            '${m['name']}'.toUpperCase().contains(q) ||
            '${m['category']}'.toUpperCase().contains(q))
        .toList();
  }

  @override
  Widget build(BuildContext context) {
    final rows = _filtered;
    final custom = query.trim().toUpperCase();
    final customValid = RegExp(r'^[A-Z0-9]{2,12}/[A-Z0-9]{2,6}$').hasMatch(custom) &&
        !markets.any((m) => m['symbol'] == custom);
    final children = <Widget>[];
    String? lastCategory;
    for (final m in rows) {
      final cat = '${m['category']}';
      if (cat != lastCategory) {
        lastCategory = cat;
        children.add(Padding(
          padding: const EdgeInsets.fromLTRB(16, 14, 16, 4),
          child: Text(cat.toUpperCase(),
              style: const TextStyle(
                  fontSize: 11, letterSpacing: 1, color: TradeosColors.textMuted)),
        ));
      }
      final available = m['available'];
      final unavailable = available == false;
      children.add(ListTile(
        dense: true,
        enabled: !unavailable,
        selected: m['symbol'] == widget.current,
        title: Text('${m['symbol']}', style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: Text(
          unavailable ? '${m['name']} · not listed on this venue right now' : '${m['name']}',
          style: const TextStyle(fontSize: 12),
        ),
        trailing: m['symbol'] == widget.current
            ? const Icon(Icons.check, color: TradeosColors.accent)
            : null,
        onTap: unavailable ? null : () => Navigator.pop(context, '${m['symbol']}'),
      ));
    }

    return SafeArea(
      child: SizedBox(
        height: MediaQuery.of(context).size.height * 0.8,
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
              child: TextField(
                autofocus: false,
                decoration: const InputDecoration(
                  prefixIcon: Icon(Icons.search),
                  hintText: 'Search pairs, e.g. SOL, gold, ETF',
                ),
                onChanged: (v) => setState(() => query = v),
              ),
            ),
            if (!loading && error == null && !checked && widget.venue != 'paper')
              const Padding(
                padding: EdgeInsets.symmetric(horizontal: 16),
                child: Text(
                  "Couldn't confirm which pairs this venue lists right now.",
                  style: TextStyle(fontSize: 11, color: TradeosColors.warning),
                ),
              ),
            Expanded(
              child: loading
                  ? const Center(child: CircularProgressIndicator())
                  : error != null
                      ? Center(child: Text(error!, style: const TextStyle(color: TradeosColors.loss)))
                      : ListView(children: [
                          ...children,
                          if (customValid)
                            ListTile(
                              leading: const Icon(Icons.edit),
                              title: Text('Use "$custom"'),
                              subtitle: const Text('Custom pair — make sure the venue lists it'),
                              onTap: () => Navigator.pop(context, custom),
                            ),
                          if (rows.isEmpty && !customValid)
                            const Padding(
                              padding: EdgeInsets.all(24),
                              child: Text('No matching pairs. Type BASE/QUOTE for a custom pair.',
                                  style: TextStyle(color: TradeosColors.textMuted)),
                            ),
                        ]),
            ),
          ],
        ),
      ),
    );
  }
}
