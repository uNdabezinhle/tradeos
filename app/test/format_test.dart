import 'package:flutter_test/flutter_test.dart';
import 'package:tradeos_app/theme/format.dart';

void main() {
  setUp(() => NumberDisplay.decimals = 4);

  test('defaults to 4 decimals', () {
    expect(fmtPrice('89991.12000000'), '89991.1200');
    expect(fmtAmount('1000'), '1000.0000');
    expect(fmtAmount('-3.456789'), '-3.4568');
    expect(fmtAmount(null), '—');
    expect(fmtAmount('n/a'), 'n/a');
  });

  test('follows the chosen decimals', () {
    NumberDisplay.decimals = 2;
    expect(fmtPrice(90000), '90000.00');
    expect(fmtAmount('2.5'), '2.50');
    NumberDisplay.decimals = 8;
    expect(fmtAmount('1.5'), '1.50000000');
    expect(fmtPrice('0.5', decimals: 2), '0.50');
  });

  test('prices under 1 keep 4 significant digits', () {
    NumberDisplay.decimals = 2;
    expect(fmtPrice('0.0000123456'), '0.00001235');
    expect(fmtPrice('0.123456'), '0.1235');
    NumberDisplay.decimals = 4;
    expect(fmtPrice('0.5'), '0.5000');
    expect(fmtPrice(0), '0.0000');
  });
}
