// Number formatting for anything shown as a price or an amount of money.
//
// Rule: 2 decimals everywhere. The one exception is a price under 1 (e.g. PEPE,
// DOGE, ADA), where 2 decimals would show 0.00, so it keeps 4 significant
// digits. Quantities, unit counts and percentages are not formatted here.

import 'dart:math';

double? toDouble(dynamic v) {
  if (v == null) return null;
  if (v is num) return v.toDouble();
  return double.tryParse('$v'.trim());
}

/// Money / balances / P&L / fees: always 2 decimals. Non-numbers pass through.
String fmt2(dynamic v, {String empty = '—'}) {
  if (v == null || '$v'.isEmpty) return empty;
  final d = toDouble(v);
  return d == null ? '$v' : d.toStringAsFixed(2);
}

/// Market prices: 2 decimals, except prices below 1 keep 4 significant digits.
String fmtPrice(dynamic v, {String empty = '—'}) {
  if (v == null || '$v'.isEmpty) return empty;
  final d = toDouble(v);
  if (d == null) return '$v';
  if (d != 0 && d.abs() < 1) {
    // 4 significant digits, trailing zeros trimmed, never fewer than 2 decimals.
    final decimals = 3 - (log(d.abs()) / ln10).floor();
    var s = d.toStringAsFixed(decimals.clamp(2, 12));
    while (s.contains('.') && s.split('.')[1].length > 2 && s.endsWith('0')) {
      s = s.substring(0, s.length - 1);
    }
    return s;
  }
  return d.toStringAsFixed(2);
}
