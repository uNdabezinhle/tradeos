import 'dart:async';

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

/// Popular pairs first; typing searches the venue's full market list on the
/// server; category chips browse it.
class _MarketSheetState extends State<_MarketSheet> {
  List<Map<String, dynamic>> popular = [];
  List<Map<String, dynamic>> results = [];
  List<Map<String, dynamic>> categories = [];
  Map<String, dynamic> full = {};
  bool checked = false;
  bool loading = true;
  bool searching = false;
  bool refreshing = false;
  String? error;
  String query = '';
  String category = '';
  int total = 0;
  Timer? _debounce;
  int _seq = 0;

  bool get _fullReady => full['status'] == 'ok';
  bool get _browsing => query.trim().isNotEmpty || category.isNotEmpty;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _debounce?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final data =
          await context.read<PortfolioState>().searchMarkets(widget.venue, limit: 200);
      if (!mounted) return;
      setState(() {
        popular = _rows(data['markets']);
        categories = _rows(data['categories']);
        full = Map<String, dynamic>.from(data['full'] as Map? ?? {});
        checked = data['checked'] == true;
        loading = false;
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

  List<Map<String, dynamic>> _rows(dynamic raw) =>
      ((raw as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();

  void _onQuery(String v) {
    setState(() => query = v);
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 300), _search);
  }

  Future<void> _search() async {
    if (!_browsing) {
      setState(() => results = []);
      return;
    }
    if (!_fullReady) return; // filter the popular list locally
    final seq = ++_seq;
    setState(() => searching = true);
    try {
      final data = await context
          .read<PortfolioState>()
          .searchMarkets(widget.venue, q: query.trim(), category: category);
      if (!mounted || seq != _seq) return;
      setState(() {
        results = _rows(data['markets']);
        total = (data['total'] as num?)?.toInt() ?? results.length;
      });
    } catch (e) {
      if (mounted && seq == _seq) setState(() => error = e.toString());
    } finally {
      if (mounted && seq == _seq) setState(() => searching = false);
    }
  }

  Future<void> _refresh() async {
    setState(() {
      refreshing = true;
      error = null;
    });
    try {
      final r = await context.read<PortfolioState>().refreshMarkets(widget.venue);
      if (!mounted) return;
      if (r['detail'] != null && '${r['detail']}'.isNotEmpty) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text('${r['detail']}')));
      }
      await _load();
      await _search();
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => refreshing = false);
    }
  }

  List<Map<String, dynamic>> get _shown {
    if (!_browsing) return popular;
    if (_fullReady) return results;
    final q = query.trim().toUpperCase();
    return popular
        .where((m) =>
            (category.isEmpty || m['category'] == category) &&
            ('${m['symbol']}'.toUpperCase().contains(q) ||
                '${m['name']}'.toUpperCase().contains(q) ||
                '${m['category']}'.toUpperCase().contains(q)))
        .toList();
  }

  String _statusLine() {
    final status = '${full['status'] ?? ''}';
    final count = (full['count'] as num?)?.toInt() ?? 0;
    switch (status) {
      case 'ok':
        return '$count markets on this venue · showing popular pairs. Search or pick a '
            'category to see the rest.';
      case 'syncing':
        return 'Loading the full market list… showing popular pairs for now.';
      case 'needs_key':
        return 'Add your API key for this venue in Settings → Exchange API keys to see '
            'every market your account offers.';
      case 'failed':
        return 'Couldn\'t load the full list: ${full['detail'] ?? ''}';
      default:
        return '';
    }
  }

  @override
  Widget build(BuildContext context) {
    final rows = _shown;
    final custom = query.trim().toUpperCase();
    final customValid = RegExp(r'^[A-Z0-9]{2,20}/[A-Z0-9]{2,6}$').hasMatch(custom) &&
        !rows.any((m) => m['symbol'] == custom);
    final children = <Widget>[];
    String? lastCategory;
    final grouped = !_browsing || !_fullReady;
    for (final m in rows) {
      final cat = '${m['category']}';
      if (grouped && cat != lastCategory) {
        lastCategory = cat;
        children.add(Padding(
          padding: const EdgeInsets.fromLTRB(16, 14, 16, 4),
          child: Text(cat.toUpperCase(),
              style: const TextStyle(
                  fontSize: 11, letterSpacing: 1, color: TradeosColors.textMuted)),
        ));
      }
      final unavailable = m['available'] == false;
      final sub = [
        if ('${m['name'] ?? ''}'.isNotEmpty) '${m['name']}',
        if (!grouped) cat,
        if (m['popular'] == true && _browsing) 'Popular',
        if (unavailable) 'not listed on this venue right now',
      ].join(' · ');
      children.add(ListTile(
        dense: true,
        enabled: !unavailable,
        selected: m['symbol'] == widget.current,
        title: Text('${m['symbol']}', style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: sub.isEmpty ? null : Text(sub, style: const TextStyle(fontSize: 12)),
        trailing: m['symbol'] == widget.current
            ? const Icon(Icons.check, color: TradeosColors.accent)
            : null,
        onTap: unavailable ? null : () => Navigator.pop(context, '${m['symbol']}'),
      ));
    }
    if (_browsing && _fullReady && total > rows.length) {
      children.add(Padding(
        padding: const EdgeInsets.all(16),
        child: Text('Showing ${rows.length} of $total. Type more to narrow it down.',
            style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12)),
      ));
    }
    final userVenue = widget.venue == 'metatrader' || widget.venue == 'alpaca';
    final statusLine = _statusLine();

    return SafeArea(
      child: SizedBox(
        height: MediaQuery.of(context).size.height * 0.85,
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
              child: TextField(
                decoration: InputDecoration(
                  prefixIcon: const Icon(Icons.search),
                  suffixIcon: searching
                      ? const Padding(
                          padding: EdgeInsets.all(12),
                          child: SizedBox(
                              width: 16, height: 16,
                              child: CircularProgressIndicator(strokeWidth: 2)))
                      : null,
                  hintText: 'Search, e.g. SOL, ZAR, gold, GER40, AAPL',
                ),
                onChanged: _onQuery,
              ),
            ),
            if (categories.isNotEmpty)
              SizedBox(
                height: 40,
                child: ListView(
                  scrollDirection: Axis.horizontal,
                  padding: const EdgeInsets.symmetric(horizontal: 12),
                  children: [
                    for (final c in [
                      {'name': '', 'count': null},
                      ...categories
                    ])
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 4),
                        child: ChoiceChip(
                          label: Text('${c['name']}'.isEmpty
                              ? 'All'
                              : '${c['name']}${c['count'] != null && c['count'] != 0 ? ' (${c['count']})' : ''}'),
                          selected: category == '${c['name']}',
                          onSelected: (_) {
                            setState(() => category = '${c['name']}');
                            _search();
                          },
                        ),
                      ),
                  ],
                ),
              ),
            if (statusLine.isNotEmpty || userVenue)
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 6, 8, 0),
                child: Row(children: [
                  Expanded(
                    child: Text(statusLine,
                        style: TextStyle(
                            fontSize: 11,
                            color: full['status'] == 'failed'
                                ? TradeosColors.warning
                                : TradeosColors.textMuted)),
                  ),
                  if (userVenue && full['status'] != 'needs_key')
                    TextButton(
                      onPressed: refreshing ? null : _refresh,
                      child: Text(refreshing ? 'Refreshing…' : 'Refresh'),
                    ),
                ]),
              ),
            if (!loading && error == null && !checked && widget.venue != 'paper' &&
                !_fullReady)
              const Padding(
                padding: EdgeInsets.symmetric(horizontal: 16),
                child: Text(
                  "Couldn't confirm which pairs this venue lists right now.",
                  style: TextStyle(fontSize: 11, color: TradeosColors.warning),
                ),
              ),
            if (error != null)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                child: Text(error!, style: const TextStyle(color: TradeosColors.loss, fontSize: 12)),
              ),
            Expanded(
              child: loading
                  ? const Center(child: CircularProgressIndicator())
                  : ListView(children: [
                      ...children,
                      if (customValid)
                        ListTile(
                          leading: const Icon(Icons.edit),
                          title: Text('Use "$custom"'),
                          subtitle: const Text('Custom pair: make sure the venue lists it'),
                          onTap: () => Navigator.pop(context, custom),
                        ),
                      if (rows.isEmpty && !customValid && !searching)
                        const Padding(
                          padding: EdgeInsets.all(24),
                          child: Text('No matching markets. Type BASE/QUOTE for a custom pair.',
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
