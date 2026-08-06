import 'package:flutter_test/flutter_test.dart';
import 'package:tradeos_app/theme/tokens.dart';

void main() {
  test('mode labels and colours are defined', () {
    expect(modeLabel('shadow'), 'SHADOW');
    expect(modeLabel('live'), 'LIVE');
    expect(modeLabel('simulated'), 'SIMULATED');
    expect(pnlColor(1), TradeosColors.profit);
    expect(pnlColor(-1), TradeosColors.loss);
  });
}
