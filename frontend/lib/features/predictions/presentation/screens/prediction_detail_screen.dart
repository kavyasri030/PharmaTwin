import 'package:flutter/material.dart';
import '../../../../core/theme/app_theme.dart';

class PredictionDetailScreen extends StatelessWidget {
  final String predictionId;
  const PredictionDetailScreen({super.key, required this.predictionId});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppTheme.bgDeep,
      appBar: AppBar(title: Text('PREDICTION $predictionId')),
      body: const Center(
        child: Text(
          'Prediction Detail',
          style: TextStyle(color: AppTheme.textPrimary),
        ),
      ),
    );
  }
}
