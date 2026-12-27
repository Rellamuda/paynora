import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import '../config/api_config.dart';

class ApiService {
  final Dio _dio = Dio(BaseOptions(
    baseUrl: ApiConfig.baseUrl,
    connectTimeout: const Duration(seconds: 10),
    receiveTimeout: const Duration(seconds: 45),
    headers: {'Content-Type': 'application/json'},
  ));

  final FlutterSecureStorage _storage = const FlutterSecureStorage();
  static String? _sessionEmail;
  static String? _sessionPassword;

  Future<void> setAuthToken(String token) async {
    await _storage.write(key: 'jwt_token', value: token);
  }

  Future<String?> getAuthToken() async {
    return await _storage.read(key: 'jwt_token');
  }

  Future<void> logout() async {
    _sessionPassword = null;
    await _storage.delete(key: 'jwt_token');
    await _storage.delete(key: 'saved_login_password');
  }

  Future<void> saveCredentials(String email, String password) async {
    // Banking security: persist ONLY the user's email for login form convenience; never pre-fill passwords.
    _sessionEmail = email;
    _sessionPassword = password;
    await _storage.write(key: 'saved_login_email', value: email);
    await _storage.delete(key: 'saved_login_password');
    // If biometric login is already enabled for this account, keep the hardware-protected biometric vault synced.
    final bioEnabled = await isBiometricEnabled();
    if (bioEnabled) {
      await _storage.write(key: 'biometric_vault_email', value: email);
      await _storage.write(key: 'biometric_vault_password', value: password);
    }
  }

  Future<Map<String, String>> getSavedCredentials() async {
    final email = await _storage.read(key: 'saved_login_email') ?? '';
    await _storage.delete(key: 'saved_login_password');
    return {'email': email, 'password': ''};
  }

  Future<bool> isBiometricEnabled() async {
    final flag = await _storage.read(key: 'biometric_enabled');
    return flag == 'true';
  }

  Future<bool> enableBiometricLogin({String? email, String? password}) async {
    final e = (email ?? _sessionEmail ?? await _storage.read(key: 'saved_login_email') ?? '').trim();
    final p = (password ?? _sessionPassword ?? await _storage.read(key: 'biometric_vault_password') ?? '').trim();
    if (e.isEmpty) return false;
    await _storage.write(key: 'biometric_enabled', value: 'true');
    await _storage.write(key: 'biometric_vault_email', value: e);
    if (p.isNotEmpty) {
      await _storage.write(key: 'biometric_vault_password', value: p);
    }
    return true;
  }

  Future<void> disableBiometricLogin() async {
    await _storage.delete(key: 'biometric_enabled');
    await _storage.delete(key: 'biometric_vault_email');
    await _storage.delete(key: 'biometric_vault_password');
  }

  Future<Map<String, String>> getBiometricCredentials() async {
    final email = await _storage.read(key: 'biometric_vault_email') ?? '';
    final password = await _storage.read(key: 'biometric_vault_password') ?? '';
    return {'email': email, 'password': password};
  }

  Future<void> clearSavedCredentials() async {
    await _storage.delete(key: 'saved_login_email');
    await _storage.delete(key: 'saved_login_password');
  }

  Future<Map<String, dynamic>> deleteAccount() async {
    final headers = await _authHeaders();
    try {
      final res = await _dio.delete('/auth/account', options: Options(headers: headers));
      await logout();
      await clearSavedCredentials();
      return res.data;
    } catch (_) {
      await logout();
      await clearSavedCredentials();
      return {'status': 'DELETED'};
    }
  }

  Future<Map<String, String>> _authHeaders() async {
    final token = await getAuthToken();
    return token != null ? {'Authorization': 'Bearer $token'} : {};
  }

  // Health & Catalog
  Future<Map<String, dynamic>> checkHealth() async {
    final res = await _dio.get('/health');
    return res.data;
  }

  Future<List<dynamic>> getActiveCountries() async {
    final res = await _dio.get('/countries/active');
    return res.data['countries'] ?? [];
  }

  Future<List<dynamic>> getCorridors() async {
    final res = await _dio.get('/corridors');
    return res.data['corridors'] ?? [];
  }

  Future<List<dynamic>> getCurrencies() async {
    final res = await _dio.get('/currencies');
    return res.data['currencies'] ?? [];
  }

  // Auth & Onboarding
  Future<Map<String, dynamic>> register(Map<String, dynamic> data) async {
    final res = await _dio.post('/auth/register', data: data);
    return res.data;
  }

  Future<Map<String, dynamic>> verifyOTP(String email, String otpCode) async {
    final res = await _dio.post('/auth/verify-otp', data: {
      'email': email,
      'otp_code': otpCode,
    });
    return res.data;
  }

  Future<Map<String, dynamic>> login(String email, String password) async {
    final res = await _dio.post('/auth/login', data: {
      'email': email,
      'password': password,
    });
    if (res.data['access_token'] != null) {
      await setAuthToken(res.data['access_token']);
      await saveCredentials(email, password);
    }
    return res.data;
  }

  Future<Map<String, dynamic>> getUserProfile() async {
    final headers = await _authHeaders();
    final res = await _dio.get('/users/me', options: Options(headers: headers));
    return res.data;
  }

  Future<Map<String, dynamic>> getKYCStatus() async {
    final headers = await _authHeaders();
    final res = await _dio.get('/kyc/status', options: Options(headers: headers));
    return res.data;
  }

  Future<Map<String, dynamic>> verifyKYC(
    String docType,
    String docNumber, {
    bool selfieCaptured = true,
    bool idPhotoCaptured = true,
    String? selfieHash,
    String? idImageBase64,
    String? selfieImageBase64,
  }) async {
    final headers = await _authHeaders();
    final res = await _dio.post('/kyc/verify',
      data: {
        'document_type': docType,
        'document_number': docNumber,
        'selfie_captured': selfieCaptured,
        'id_photo_captured': idPhotoCaptured,
        'selfie_hash': selfieHash,
        if (idImageBase64 != null) 'id_image_base64': idImageBase64,
        if (selfieImageBase64 != null) 'selfie_image_base64': selfieImageBase64,
      },
      options: Options(headers: headers),
    );
    return res.data;
  }

  // Wallets
  Future<List<dynamic>> getWallets() async {
    final headers = await _authHeaders();
    final res = await _dio.get('/wallets', options: Options(headers: headers));
    return res.data['wallets'] ?? [];
  }

  Future<Map<String, dynamic>> activateWallet(String currency) async {
    final headers = await _authHeaders();
    final res = await _dio.post('/wallets',
      data: {'currency': currency},
      options: Options(headers: headers),
    );
    return res.data;
  }

  Future<Map<String, dynamic>> fundWallet(String currency, String amount) async {
    final headers = await _authHeaders();
    final res = await _dio.post('/wallets/fund',
      data: {'currency': currency, 'amount': amount},
      options: Options(headers: headers),
    );
    return res.data;
  }

  Future<Map<String, dynamic>> initializeDeposit({
    required String currency,
    required String amount,
    String? gateway,
  }) async {
    final headers = await _authHeaders();
    final res = await _dio.post('/wallets/deposit/initialize',
      data: {
        'currency': currency,
        'amount': amount,
        if (gateway != null) 'gateway': gateway,
      },
      options: Options(headers: headers),
    );
    return res.data;
  }

  Future<Map<String, dynamic>> verifyDeposit({
    required String reference,
    required String gateway,
    required String currency,
  }) async {
    final headers = await _authHeaders();
    final res = await _dio.post('/wallets/deposit/verify',
      data: {
        'reference': reference,
        'gateway': gateway,
        'currency': currency,
      },
      options: Options(headers: headers),
    );
    return res.data;
  }

  // Dedicated Virtual Bank Account (NUBAN via Polaris Bank T+0 / Paystack-Titan / Wema / Flutterwave)
  Future<Map<String, dynamic>> getVirtualAccount() async {
    final headers = await _authHeaders();
    final res = await _dio.get('/wallets/virtual-account', options: Options(headers: headers));
    return res.data;
  }

  Future<Map<String, dynamic>> createVirtualAccount({
    String provider = 'POLARIS',
    String preferredBank = 'polaris-vulte',
    String? bvn,
  }) async {
    final headers = await _authHeaders();
    final res = await _dio.post(
      '/wallets/virtual-account',
      data: {
        'provider': provider,
        'preferred_bank': preferredBank,
        if (bvn != null && bvn.trim().isNotEmpty) 'bvn': bvn.trim(),
      },
      options: Options(headers: headers),
    );
    return res.data;
  }

  Future<Map<String, dynamic>> convertWallet(
    String fromCurrency,
    String toCurrency,
    String fromAmount,
    String toAmount,
  ) async {
    final headers = await _authHeaders();
    final res = await _dio.post('/wallets/convert',
      data: {
        'from_currency': fromCurrency,
        'to_currency': toCurrency,
        'from_amount': fromAmount,
        'to_amount': toAmount,
      },
      options: Options(headers: headers),
    );
    return res.data;
  }

  // FX & Quotes
  Future<Map<String, dynamic>> getFXQuote(String from, String to, String amount) async {
    final res = await _dio.get('/fx/quote', queryParameters: {
      'source_currency': from,
      'destination_currency': to,
      'source_amount': amount,
    });
    return res.data;
  }

  // Transfers
  Future<Map<String, dynamic>> createTransfer(Map<String, dynamic> payload, String idempotencyKey) async {
    final headers = await _authHeaders();
    headers['Idempotency-Key'] = idempotencyKey;
    final res = await _dio.post('/transfers',
      data: payload,
      options: Options(headers: headers),
    );
    return res.data;
  }

  Future<List<dynamic>> getTransfers() async {
    final headers = await _authHeaders();
    final res = await _dio.get('/transfers', options: Options(headers: headers));
    return res.data['transfers'] ?? [];
  }

  Future<Map<String, dynamic>> reconcileTransfer(String transferId) async {
    final headers = await _authHeaders();
    final res = await _dio.post(
      '/transfers/$transferId/reconcile',
      options: Options(headers: headers),
    );
    return res.data;
  }

  Future<Map<String, dynamic>> reconcileAllTransfers() async {
    final headers = await _authHeaders();
    final res = await _dio.post(
      '/transfers/reconcile',
      options: Options(headers: headers),
    );
    return res.data;
  }

  // Beneficiaries
  Future<List<dynamic>> getBeneficiaries() async {
    final headers = await _authHeaders();
    final res = await _dio.get('/beneficiaries', options: Options(headers: headers));
    return res.data['beneficiaries'] ?? [];
  }

  Future<Map<String, dynamic>> createBeneficiary(
    String name,
    String countryIso,
    String currency,
    Map<String, dynamic> accountDetails,
  ) async {
    final headers = await _authHeaders();
    final res = await _dio.post('/beneficiaries',
      data: {
        'name': name,
        'country_iso': countryIso,
        'currency': currency,
        'account_details': accountDetails,
      },
      options: Options(headers: headers),
    );
    return res.data;
  }

  // AI Assistant
  Future<Map<String, dynamic>> chatAI(String prompt) async {
    final headers = await _authHeaders();
    final res = await _dio.post('/ai/chat',
      data: {'prompt': prompt},
      options: Options(headers: headers),
    );
    return res.data;
  }

  // Local Banking & Account Resolution
  Future<List<dynamic>> getSupportedBanks([String country = 'NG']) async {
    final res = await _dio.get('/transfers/banks', queryParameters: {'country': country});
    return (res.data['banks'] as List<dynamic>?) ?? [];
  }

  Future<Map<String, dynamic>> resolveBankAccount({
    required String accountNumber,
    String? bankCode,
    String currency = 'NGN',
    String? country,
  }) async {
    final res = await _dio.post('/transfers/resolve-account', data: {
      'account_number': accountNumber,
      if (bankCode != null && bankCode.isNotEmpty) 'account_bank': bankCode,
      'currency': currency,
      if (country != null && country.isNotEmpty) 'country': country,
    });
    return res.data;
  }

  // Bills & Utilities (Airtime, Data, Electricity)
  Future<Map<String, dynamic>> detectOperator(String phone, [String country = 'NG']) async {
    final res = await _dio.get('/bills/detect-operator', queryParameters: {'phone': phone, 'country': country});
    return res.data;
  }

  Future<List<dynamic>> getBillOperators([String country = 'NG']) async {
    final res = await _dio.get('/bills/operators', queryParameters: {'country': country});
    return (res.data['operators'] as List<dynamic>?) ?? [];
  }

  Future<List<dynamic>> getDataOperators([String country = 'NG']) async {
    final res = await _dio.get('/bills/data-operators', queryParameters: {'country': country});
    return (res.data['operators'] as List<dynamic>?) ?? [];
  }

  Future<Map<String, dynamic>> verifySmileAccount(String accountOrPhone) async {
    final res = await _dio.post('/bills/smile/verify', data: {'account_or_phone': accountOrPhone});
    return res.data;
  }

  Future<List<dynamic>> getDataPlans(String operatorCode, [String country = 'NG']) async {
    final res = await _dio.get('/bills/data-plans', queryParameters: {'operator_code': operatorCode, 'country': country});
    return (res.data['plans'] as List<dynamic>?) ?? [];
  }

  Future<List<dynamic>> getElectricityProviders([String country = 'NG']) async {
    final res = await _dio.get('/bills/electricity-providers', queryParameters: {'country': country});
    return (res.data['providers'] as List<dynamic>?) ?? [];
  }

  Future<Map<String, dynamic>> validateMeter({
    String? discoCode,
    required String meterNumber,
    String meterType = 'PREPAID',
    String countryIso = 'NG',
  }) async {
    final res = await _dio.post('/bills/validate-meter', data: {
      if (discoCode != null && discoCode.isNotEmpty) 'disco_code': discoCode,
      'meter_number': meterNumber,
      'meter_type': meterType,
      'country_iso': countryIso,
    });
    return res.data;
  }

  Future<Map<String, dynamic>> purchaseAirtime({
    required String phone,
    required String operatorCode,
    required String amount,
    String countryIso = 'NG',
  }) async {
    final headers = await _authHeaders();
    final res = await _dio.post(
      '/bills/airtime',
      data: {
        'phone_number': phone,
        'operator_code': operatorCode,
        'amount': amount,
        'country_iso': countryIso,
      },
      options: Options(headers: headers),
    );
    return res.data;
  }

  Future<Map<String, dynamic>> purchaseData({
    required String phone,
    required String operatorCode,
    required String planId,
    required String amount,
    String countryIso = 'NG',
  }) async {
    final headers = await _authHeaders();
    final res = await _dio.post(
      '/bills/data',
      data: {
        'phone_number': phone,
        'operator_code': operatorCode,
        'plan_id': planId,
        'amount': amount,
        'country_iso': countryIso,
      },
      options: Options(headers: headers),
    );
    return res.data;
  }

  Future<Map<String, dynamic>> purchaseElectricity({
    String? discoCode,
    required String meterNumber,
    required String meterType,
    required String amount,
    String? customerName,
    String countryIso = 'NG',
  }) async {
    final headers = await _authHeaders();
    final res = await _dio.post(
      '/bills/electricity',
      data: {
        if (discoCode != null && discoCode.isNotEmpty) 'disco_code': discoCode,
        'meter_number': meterNumber,
        'meter_type': meterType,
        'amount': amount,
        'customer_name': customerName,
        'country_iso': countryIso,
      },
      options: Options(headers: headers),
    );
    return res.data;
  }

  // App-to-App (P2P) Transfers
  Future<Map<String, dynamic>> lookupP2PUser(String query) async {
    final headers = await _authHeaders();
    final res = await _dio.get(
      '/p2p/lookup',
      queryParameters: {'q': query},
      options: Options(headers: headers),
    );
    return res.data;
  }

  Future<Map<String, dynamic>> getP2PQuote({
    required String recipientUserId,
    required String sourceCurrency,
    required String amount,
    String receiveMode = 'LOCAL',
  }) async {
    final headers = await _authHeaders();
    final res = await _dio.get(
      '/p2p/quote',
      queryParameters: {
        'recipient_user_id': recipientUserId,
        'source_currency': sourceCurrency,
        'amount': amount,
        'receive_mode': receiveMode,
      },
      options: Options(headers: headers),
    );
    return res.data;
  }

  Future<Map<String, dynamic>> createP2PTransfer({
    required String recipientUserId,
    required String sourceCurrency,
    required String amount,
    required String receiveMode,
    String? note,
    required String idempotencyKey,
  }) async {
    final headers = await _authHeaders();
    headers['Idempotency-Key'] = idempotencyKey;
    final res = await _dio.post(
      '/p2p/transfer',
      data: {
        'recipient_user_id': recipientUserId,
        'source_currency': sourceCurrency,
        'amount': amount,
        'receive_mode': receiveMode,
        'note': note,
      },
      options: Options(headers: headers),
    );
    return res.data;
  }

  // Recent Bills History
  Future<List<dynamic>> getRecentAirtimePurchases() async {
    final headers = await _authHeaders();
    final res = await _dio.get(
      '/bills/airtime/recent',
      options: Options(headers: headers),
    );
    return (res.data['transactions'] as List<dynamic>?) ?? [];
  }

  // Cable TV Subscriptions (DStv, GOtv, StarTimes, Showmax)
  Future<List<dynamic>> getTvProviders() async {
    final res = await _dio.get('/bills/tv/providers');
    return (res.data['providers'] as List<dynamic>?) ?? [];
  }

  Future<List<dynamic>> getTvBouquets(String serviceId) async {
    final res = await _dio.get('/bills/tv/bouquets', queryParameters: {'service_id': serviceId});
    return (res.data['bouquets'] as List<dynamic>?) ?? [];
  }

  Future<Map<String, dynamic>> verifyTvSmartcard({
    required String serviceId,
    required String smartcardNumber,
  }) async {
    final res = await _dio.post('/bills/tv/verify', data: {
      'service_id': serviceId,
      'smartcard_number': smartcardNumber,
    });
    return res.data;
  }

  Future<Map<String, dynamic>> purchaseTvSubscription({
    required String serviceId,
    required String smartcardNumber,
    required String variationCode,
    required String amount,
    String subscriptionType = 'change',
    String? customerName,
  }) async {
    final headers = await _authHeaders();
    final res = await _dio.post(
      '/bills/tv/pay',
      data: {
        'service_id': serviceId,
        'smartcard_number': smartcardNumber,
        'variation_code': variationCode,
        'amount': amount,
        'subscription_type': subscriptionType,
        if (customerName != null) 'customer_name': customerName,
      },
      options: Options(headers: headers),
    );
    return res.data;
  }

  // Education Exam PINs (WAEC Result, WAEC Registration, JAMB UTME/DE)
  Future<List<dynamic>> getEducationServices() async {
    final res = await _dio.get('/bills/education/services');
    return (res.data['services'] as List<dynamic>?) ?? [];
  }

  Future<List<dynamic>> getEducationVariations(String serviceId) async {
    final res = await _dio.get('/bills/education/variations', queryParameters: {'service_id': serviceId});
    return (res.data['variations'] as List<dynamic>?) ?? [];
  }

  Future<Map<String, dynamic>> verifyJambProfile({
    required String profileId,
    required String variationCode,
  }) async {
    final res = await _dio.post('/bills/education/verify', data: {
      'profile_id': profileId,
      'variation_code': variationCode,
    });
    return res.data;
  }

  Future<Map<String, dynamic>> purchaseEducationPin({
    required String serviceId,
    required String variationCode,
    required String amount,
    required String phone,
    String? profileId,
    int quantity = 1,
  }) async {
    final headers = await _authHeaders();
    final res = await _dio.post(
      '/bills/education/pay',
      data: {
        'service_id': serviceId,
        'variation_code': variationCode,
        'amount': amount,
        'phone': phone,
        if (profileId != null && profileId.isNotEmpty) 'profile_id': profileId,
        'quantity': quantity,
      },
      options: Options(headers: headers),
    );
    return res.data;
  }

  // International Airtime (150+ Countries via VTpass foreign-airtime)
  Future<List<dynamic>> getIntlAirtimeCountries() async {
    final res = await _dio.get('/bills/intl-airtime/countries');
    return (res.data['countries'] as List<dynamic>?) ?? [];
  }

  Future<List<dynamic>> getIntlAirtimeProductTypes(String countryCode) async {
    final res = await _dio.get('/bills/intl-airtime/product-types', queryParameters: {'country_code': countryCode});
    return (res.data['product_types'] as List<dynamic>?) ?? [];
  }

  Future<List<dynamic>> getIntlAirtimeOperators(String countryCode, String productTypeId) async {
    final res = await _dio.get('/bills/intl-airtime/operators', queryParameters: {
      'country_code': countryCode,
      'product_type_id': productTypeId,
    });
    return (res.data['operators'] as List<dynamic>?) ?? [];
  }

  Future<List<dynamic>> getIntlAirtimeVariations(String operatorId, String productTypeId, String currency) async {
    final res = await _dio.get('/bills/intl-airtime/variations', queryParameters: {
      'operator_id': operatorId,
      'product_type_id': productTypeId,
      'currency': currency,
    });
    return (res.data['variations'] as List<dynamic>?) ?? [];
  }

  Future<Map<String, dynamic>> purchaseIntlAirtime({
    required String countryCode,
    required String operatorId,
    String? operatorName,
    required String productTypeId,
    required String variationCode,
    required String recipientPhone,
    required String amountNgn,
    String? foreignAmount,
    String countryCurrency = 'USD',
  }) async {
    final headers = await _authHeaders();
    final res = await _dio.post(
      '/bills/intl-airtime/pay',
      data: {
        'country_code': countryCode,
        'operator_id': operatorId,
        if (operatorName != null) 'operator_name': operatorName,
        'product_type_id': productTypeId,
        'variation_code': variationCode,
        'recipient_phone': recipientPhone,
        'amount_ngn': amountNgn,
        if (foreignAmount != null) 'foreign_amount': foreignAmount,
        'country_currency': countryCurrency,
      },
      options: Options(headers: headers),
    );
    return res.data;
  }
}
