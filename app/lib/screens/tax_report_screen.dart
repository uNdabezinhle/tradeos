import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../theme/format.dart';

/// SARS tax-year summary of live trading, with a CSV export.
class TaxReportScreen extends StatefulWidget {
  const TaxReportScreen({super.key});

  @override
  State<TaxReportScreen> createState() => _TaxReportScreenState();
}

int _currentTaxYear() {
  final now = DateTime.now();
  return now.month >= 3 ? now.year + 1 : now.year;
}

class _TaxReportScreenState extends State<TaxReportScreen> {
  late int year = _currentTaxYear();
  String mode = 'live';
  Map<String, dynamic>? report;
  String? error;
  bool busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final raw = await context.read<PortfolioState>().api.get('/api/v1/tax/report/?year=$year&mode=$mode');
      if (mounted) setState(() => report = Map<String, dynamic>.from(raw as Map));
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _copyCsv() async {
    final messenger = ScaffoldMessenger.of(context);
    try {
      final csv = await context
          .read<PortfolioState>()
          .api
          .get('/api/v1/tax/report/?year=$year&mode=$mode&export=csv');
      await Clipboard.setData(ClipboardData(text: '$csv'));
      messenger.showSnackBar(const SnackBar(content: Text('CSV copied: paste it into a spreadsheet.')));
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    }
  }

  Widget _row(String label, String? value, {bool strong = false}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 3),
        child: Row(children: [
          Expanded(child: Text(label, style: const TextStyle(fontSize: 13))),
          Text(value == null ? '—' : 'R$value',
              style: tabular(TextStyle(fontSize: 13, fontWeight: strong ? FontWeight.w800 : FontWeight.w500))),
        ]),
      );

  @override
  Widget build(BuildContext context) {
    final r = report;
    final spot = Map<String, dynamic>.from((r?['spot'] as Map?) ?? {});
    final deriv = Map<String, dynamic>.from((r?['derivatives'] as Map?) ?? {});
    final comm = Map<String, dynamic>.from((r?['commission'] as Map?) ?? {});
    final views = Map<String, dynamic>.from((r?['views'] as Map?) ?? {});
    final cap = Map<String, dynamic>.from((views['capital'] as Map?) ?? {});
    final rev = Map<String, dynamic>.from((views['revenue'] as Map?) ?? {});
    final current = _currentTaxYear();
    return Scaffold(
      appBar: AppBar(
        title: const Text('Tax report (SARS)'),
        actions: [
          IconButton(tooltip: 'Copy CSV', onPressed: r == null ? null : _copyCsv, icon: const Icon(Icons.copy_all)),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(padding: const EdgeInsets.all(16), children: [
          Row(children: [
            DropdownButton<int>(
              value: year,
              items: [
                for (final y in [current, current - 1, current - 2])
                  DropdownMenuItem(value: y, child: Text('${y - 1}/${y.toString().substring(2)} (Mar–Feb)')),
              ],
              onChanged: (v) {
                if (v == null) return;
                setState(() => year = v);
                _load();
              },
            ),
            const Spacer(),
            SegmentedButton<String>(
              showSelectedIcon: false,
              segments: const [
                ButtonSegment(value: 'live', label: Text('Live')),
                ButtonSegment(value: 'shadow', label: Text('Demo')),
              ],
              selected: {mode},
              onSelectionChanged: (s) {
                setState(() => mode = s.first);
                _load();
              },
            ),
          ]),
          if (busy) const LinearProgressIndicator(),
          if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss)),
          if (r != null) ...[
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('Spot crypto · ${spot['disposals']} disposals · FIFO',
                      style: const TextStyle(fontWeight: FontWeight.w700)),
                  _row('Proceeds', fmtAmount(spot['proceeds'])),
                  _row('Base cost', fmtAmount(spot['base_cost'])),
                  _row('Net gain', fmtAmount(spot['net_gain']), strong: true),
                  const Divider(),
                  Text('Futures / CFDs · ${deriv['closing_trades']} closing trades',
                      style: const TextStyle(fontWeight: FontWeight.w700)),
                  _row('Net result', '${deriv['net_result']}', strong: true),
                  if (comm['earned_usdt'] != '0.00' || comm['paid_usdt'] != '0.00') ...[
                    const Divider(),
                    const Text('Marketplace commission', style: TextStyle(fontWeight: FontWeight.w700)),
                    _row('Earned', comm['earned_zar'] as String?),
                    _row('Paid', comm['paid_zar'] as String?),
                  ],
                ]),
              ),
            ),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('${cap['label']}', style: const TextStyle(fontWeight: FontWeight.w700)),
                  _row('Annual exclusion', '${cap['annual_exclusion']}'),
                  _row('After exclusion', '${cap['after_exclusion']}'),
                  _row('Added to taxable income (40%)', fmtAmount(cap['taxable_amount']), strong: true),
                  Text('${cap['note']}', style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
                  const Divider(),
                  Text('${rev['label']}', style: const TextStyle(fontWeight: FontWeight.w700)),
                  _row('Added to taxable income', fmtAmount(rev['taxable_amount']), strong: true),
                  Text('${rev['note']}', style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
                ]),
              ),
            ),
            for (final w in (r['warnings'] as List? ?? []))
              ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.info_outline, color: TradeosColors.warning, size: 18),
                title: Text('$w', style: const TextStyle(fontSize: 12)),
              ),
            const SizedBox(height: 8),
            Text('${r['disclaimer']}', style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
          ],
        ]),
      ),
    );
  }
}
