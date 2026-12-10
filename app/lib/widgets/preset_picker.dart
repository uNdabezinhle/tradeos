import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';

/// The five default indicator configurations as tappable cards.
/// The selected card expands to show what it suits and what to watch for.
class PresetPicker extends StatelessWidget {
  const PresetPicker({super.key, required this.selectedKey, required this.onSelected});

  final String? selectedKey;
  final ValueChanged<Map<String, dynamic>> onSelected;

  static Color riskColor(String level) => switch (level) {
        'low' => TradeosColors.profit,
        'medium' => TradeosColors.warning,
        _ => TradeosColors.loss,
      };

  @override
  Widget build(BuildContext context) {
    final presets = context.watch<PortfolioState>().presets;
    if (presets.isEmpty) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text('Start from a preset', style: TextStyle(fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        for (final p in presets) _card(p),
      ],
    );
  }

  Widget _card(Map<String, dynamic> p) {
    final selected = p['key'] == selectedKey;
    final level = '${p['risk_level']}';
    final risk = Map<String, dynamic>.from(p['risk'] as Map? ?? {});
    final facts = [
      '${p['interval']} candles',
      'SL ${risk['stop_loss_pct']}%',
      if (risk['take_profit_pct'] != null) 'TP ${risk['take_profit_pct']}%',
      if (risk['max_hold_minutes'] != null) 'max ${risk['max_hold_minutes']} min',
      if (p['allow_short'] == true) 'long & short',
    ].join(' · ');
    return Card(
      color: selected ? TradeosColors.surfaceAlt : null,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(color: selected ? TradeosColors.accent : TradeosColors.border),
      ),
      child: InkWell(
        borderRadius: BorderRadius.circular(12),
        onTap: () => onSelected(p),
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text('${p['name']}',
                        style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
                  ),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                    decoration: BoxDecoration(
                      color: riskColor(level).withOpacity(0.15),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Text('$level risk',
                        style: TextStyle(fontSize: 11, color: riskColor(level))),
                  ),
                  if (selected) ...[
                    const SizedBox(width: 6),
                    const Icon(Icons.check_circle, size: 18, color: TradeosColors.accent),
                  ],
                ],
              ),
              const SizedBox(height: 2),
              Text('${p['style']} · ${p['strategy_name']}',
                  style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted)),
              const SizedBox(height: 6),
              Text('${p['summary']}', style: const TextStyle(fontSize: 13)),
              const SizedBox(height: 4),
              Text(facts, style: tabular(const TextStyle(fontSize: 11, color: TradeosColors.textMuted))),
              if (selected) ...[
                const SizedBox(height: 8),
                Text('Best for: ${p['best_for']}', style: const TextStyle(fontSize: 12)),
                const SizedBox(height: 2),
                Text('Watch out: ${p['watch_out']}',
                    style: const TextStyle(fontSize: 12, color: TradeosColors.warning)),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
