import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';

import '../theme/format.dart';
import '../theme/tokens.dart';

/// Y-axis labels for price and equity charts: 2 decimals (theme/format.dart).
Widget priceAxisLabel(double value, TitleMeta meta) => SideTitleWidget(
      axisSide: meta.axisSide,
      child: Text(fmtPrice(value),
          style: const TextStyle(fontSize: 10, color: TradeosColors.textMuted)),
    );
