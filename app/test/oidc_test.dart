import 'package:flutter_test/flutter_test.dart';
import 'package:tradeos_app/services/oidc.dart';

void main() {
  test('PKCE S256 challenge matches RFC 7636 appendix B', () {
    expect(
      OidcClient.challengeFor('dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk'),
      'E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM',
    );
  });

  test('Keycloak endpoints derive from the issuer', () {
    final cfg = KeycloakConfig.fromJson({
      'issuer': 'http://localhost:8180/realms/tradeos',
      'client_id': 'tradeos-app',
      'scopes': ['openid', 'email'],
    });
    expect(cfg.clientId, 'tradeos-app');
    expect(cfg.scopes, ['openid', 'email']);
    expect(cfg.tokenEndpoint.toString(),
        'http://localhost:8180/realms/tradeos/protocol/openid-connect/token');
    expect(cfg.registrationEndpoint.path,
        '/realms/tradeos/protocol/openid-connect/registrations');
  });
}
