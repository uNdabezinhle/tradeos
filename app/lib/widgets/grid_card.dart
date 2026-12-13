import 'package:flutter/material.dart';

import '../theme/tokens.dart';
import '../theme/format.dart';

/// Grid bot status: the lines, which ones hold a lot, completed round trips.
class GridCard extends StatelessWidget {
  const GridCard({super.key, required this.grid});

  final Map<String, dynamic> grid;

  @override
  Widget build(BuildContext context) {
    if (grid['active'] != true) {
      return const Card(
        child: ListTile(
          leading: Icon(Icons.grid_on_outlined),
          title: Text('Grid'),
          subtitle: Text('Lines are drawn around the price on the first tick after start.'),
        ),
      );
    }
    final lines = ((grid['lines'] as List?) ?? []).map((e) => '$e').toList();
    final holding = ((grid['holding_levels'] as List?) ?? []).map((e) => (e as num).toInt()).toSet();
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            const Icon(Icons.grid_on_outlined, size: 18),
            const SizedBox(width: 8),
            const Text('Grid', style: TextStyle(fontWeight: FontWeight.w700)),
            const Spacer(),
            Text('${grid['cycles']} round trips · ${holding.length} lot(s) held',
                style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted)),
          ]),
          const SizedBox(height: 8),
          for (var i = lines.length - 1; i >= 0; i--)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 1),
              child: Row(children: [
                SizedBox(
                  width: 110,
                  child: Text(lines[i], style: tabular(const TextStyle(fontSize: 12))),
                ),
                Expanded(
                  child: Container(
                    height: 6,
                    decoration: BoxDecoration(
                      color: holding.contains(i)
                          ? TradeosColors.profit
                          : TradeosColors.textMuted.withOpacity(0.25),
                      borderRadius: BorderRadius.circular(3),
                    ),
                  ),
                ),
                SizedBox(
                  width: 70,
                  child: Text(
                    holding.contains(i) ? ' holding' : '',
                    style: const TextStyle(fontSize: 11, color: TradeosColors.profit),
                  ),
                ),
              ]),
            ),
          const SizedBox(height: 6),
          Text('Last price ${fmtPrice(grid['last_mark'])} · range ${fmtPrice(grid['lower'])}–${fmtPrice(grid['upper'])}',
              style: tabular(const TextStyle(fontSize: 12, color: TradeosColors.textMuted))),
        ]),
      ),
    );
  }
}
