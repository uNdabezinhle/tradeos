import 'package:flutter_test/flutter_test.dart';
import 'package:tradeos_app/theme/format.dart';

void main() {
  test('prices and money show 2 decimals', () {
    expect(fmtPrice('89991.12000000'), '89991.12');
    expect(fmtPrice(90000), '90000.00');
    expect(fmt2('1000'), '1000.00');
    expect(fmt2('-3.456'), '-3.46');
    expect(fmt2(null), '—');
    expect(fmt2('n/a'), 'n/a');
  });

  test('prices under 1 keep 4 significant digits', () {
    expect(fmtPrice('0.0000123456'), '0.00001235');
    expect(fmtPrice('0.5'), '0.50');
    expect(fmtPrice('0.123456'), '0.1235');
    expect(fmtPrice(0), '0.00');
  });
}
