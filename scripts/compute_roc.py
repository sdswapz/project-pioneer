#!/usr/bin/env python3
# Project PIONEER - ROC Curve Computation
# Reference: Semantic + Contextual Intelligence Plan, PR #5

"""
Compute ROC curves and lock optimal thresholds

Usage:
    python scripts/compute_roc.py --input labeled_pairs.json --output roc_results.json

Process:
========
1. Load labeled pairs (ground truth)
2. Compute predicted scores (semantic similarity)
3. Sweep thresholds (0.70 to 0.95, step 0.01)
4. Calculate precision, recall, F1 for each threshold
5. Generate ROC curve data
6. Find optimal thresholds (≥95% precision target)
7. Export results + visualizations

Metrics:
========
- True Positives (TP): Labeled YES, predicted YES
- False Positives (FP): Labeled NO, predicted YES
- True Negatives (TN): Labeled NO, predicted NO
- False Negatives (FN): Labeled YES, predicted NO

- Precision = TP / (TP + FP)
- Recall = TP / (TP + FN)
- F1 = 2 * (Precision * Recall) / (Precision + Recall)

Target:
=======
- Dedup threshold: ≥95% precision
- Correlation threshold: ≥70% recall
"""

import sys
import json
import argparse
import logging
import numpy as np
import matplotlib.pyplot as plt
from typing import List, Dict, Any, Tuple
from pathlib import Path
from collections import defaultdict

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ROCComputer:
    """Compute ROC curves and optimal thresholds"""
    
    def __init__(self, labeled_pairs: List[Dict[str, Any]]):
        self.labeled_pairs = labeled_pairs
        self.results = {}
    
    def load_pairs(self) -> Tuple[List[float], List[int]]:
        """
        Load pairs and convert to scores + labels
        
        Returns:
            (scores, labels) where labels: 1=same, 0=different
        """
        scores = []
        labels = []
        
        for pair in self.labeled_pairs:
            # Skip 'skip' labels
            if pair['label'] == 'skip':
                continue
            
            score = pair['similarity_score']
            label = 1 if pair['label'] == 'yes' else 0
            
            scores.append(score)
            labels.append(label)
        
        logger.info(f"Loaded {len(scores)} labeled pairs")
        logger.info(f"  Positive (same): {sum(labels)} ({sum(labels)/len(labels)*100:.1f}%)")
        logger.info(f"  Negative (diff): {len(labels)-sum(labels)} ({(len(labels)-sum(labels))/len(labels)*100:.1f}%)")
        
        return scores, labels
    
    def compute_metrics(
        self,
        scores: List[float],
        labels: List[int],
        threshold: float
    ) -> Dict[str, float]:
        """
        Compute classification metrics at threshold
        
        Args:
            scores: Similarity scores
            labels: Ground truth labels (1=same, 0=different)
            threshold: Classification threshold
        
        Returns:
            Dict with precision, recall, F1, FPR
        """
        predictions = [1 if s >= threshold else 0 for s in scores]
        
        tp = sum(1 for pred, label in zip(predictions, labels) if pred == 1 and label == 1)
        fp = sum(1 for pred, label in zip(predictions, labels) if pred == 1 and label == 0)
        tn = sum(1 for pred, label in zip(predictions, labels) if pred == 0 and label == 0)
        fn = sum(1 for pred, label in zip(predictions, labels) if pred == 0 and label == 1)
        
        # Precision = TP / (TP + FP)
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        
        # Recall = TP / (TP + FN)
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        
        # F1 = 2 * P * R / (P + R)
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
        
        # False Positive Rate = FP / (FP + TN)
        fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
        
        return {
            'threshold': threshold,
            'precision': precision,
            'recall': recall,
            'f1': f1,
            'fpr': fpr,
            'tp': tp,
            'fp': fp,
            'tn': tn,
            'fn': fn
        }
    
    def sweep_thresholds(
        self,
        scores: List[float],
        labels: List[int],
        min_threshold: float = 0.70,
        max_threshold: float = 0.95,
        step: float = 0.01
    ) -> List[Dict[str, float]]:
        """
        Sweep thresholds and compute metrics
        
        Returns:
            List of metric dicts (one per threshold)
        """
        thresholds = np.arange(min_threshold, max_threshold + step, step)
        results = []
        
        for threshold in thresholds:
            metrics = self.compute_metrics(scores, labels, threshold)
            results.append(metrics)
        
        logger.info(f"Swept {len(results)} thresholds from {min_threshold} to {max_threshold}")
        
        return results
    
    def find_optimal_threshold(
        self,
        sweep_results: List[Dict[str, float]],
        min_precision: float = 0.95
    ) -> Dict[str, Any]:
        """
        Find optimal threshold that meets precision target
        
        Strategy:
        - Filter thresholds with precision ≥ min_precision
        - Among those, select threshold with highest F1 score
        
        Args:
            sweep_results: List of metric dicts from sweep
            min_precision: Minimum precision target (default: 0.95)
        
        Returns:
            Dict with optimal threshold and metrics
        """
        # Filter by precision
        candidates = [r for r in sweep_results if r['precision'] >= min_precision]
        
        if not candidates:
            logger.warning(f"No threshold meets precision ≥{min_precision}")
            # Return threshold with highest precision
            best = max(sweep_results, key=lambda r: r['precision'])
            logger.info(f"Best precision: {best['precision']:.3f} at threshold {best['threshold']:.3f}")
            return best
        
        # Select highest F1
        optimal = max(candidates, key=lambda r: r['f1'])
        
        logger.info(f"Optimal threshold: {optimal['threshold']:.3f}")
        logger.info(f"  Precision: {optimal['precision']:.3f}")
        logger.info(f"  Recall: {optimal['recall']:.3f}")
        logger.info(f"  F1: {optimal['f1']:.3f}")
        
        return optimal
    
    def plot_roc_curve(
        self,
        sweep_results: List[Dict[str, float]],
        output_file: str = 'roc_curve.png'
    ):
        """Plot ROC curve (TPR vs FPR)"""
        tpr = [r['recall'] for r in sweep_results]  # TPR = Recall
        fpr = [r['fpr'] for r in sweep_results]
        
        plt.figure(figsize=(10, 8))
        plt.plot(fpr, tpr, 'b-', linewidth=2, label='ROC Curve')
        plt.plot([0, 1], [0, 1], 'r--', linewidth=1, label='Random')
        plt.xlabel('False Positive Rate', fontsize=12)
        plt.ylabel('True Positive Rate (Recall)', fontsize=12)
        plt.title('ROC Curve - Semantic Deduplication', fontsize=14)
        plt.legend(fontsize=10)
        plt.grid(True, alpha=0.3)
        plt.tight_layout()
        plt.savefig(output_file, dpi=300)
        logger.info(f"Saved ROC curve to {output_file}")
    
    def plot_precision_recall(
        self,
        sweep_results: List[Dict[str, float]],
        output_file: str = 'precision_recall.png'
    ):
        """Plot Precision-Recall curve"""
        precision = [r['precision'] for r in sweep_results]
        recall = [r['recall'] for r in sweep_results]
        thresholds = [r['threshold'] for r in sweep_results]
        
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(16, 6))
        
        # Plot 1: Precision vs Recall
        ax1.plot(recall, precision, 'g-', linewidth=2)
        ax1.set_xlabel('Recall', fontsize=12)
        ax1.set_ylabel('Precision', fontsize=12)
        ax1.set_title('Precision-Recall Curve', fontsize=14)
        ax1.grid(True, alpha=0.3)
        ax1.axhline(y=0.95, color='r', linestyle='--', label='Target Precision (0.95)')
        ax1.legend()
        
        # Plot 2: Precision & Recall vs Threshold
        ax2.plot(thresholds, precision, 'b-', linewidth=2, label='Precision')
        ax2.plot(thresholds, recall, 'g-', linewidth=2, label='Recall')
        ax2.set_xlabel('Threshold', fontsize=12)
        ax2.set_ylabel('Score', fontsize=12)
        ax2.set_title('Precision & Recall vs Threshold', fontsize=14)
        ax2.grid(True, alpha=0.3)
        ax2.axhline(y=0.95, color='r', linestyle='--', alpha=0.5)
        ax2.legend()
        
        plt.tight_layout()
        plt.savefig(output_file, dpi=300)
        logger.info(f"Saved precision-recall curve to {output_file}")
    
    def compute_category_breakdown(
        self,
        scores: List[float],
        labels: List[int],
        optimal_threshold: float
    ) -> Dict[str, Any]:
        """
        Compute metrics broken down by category
        
        Returns:
            Dict with per-category metrics
        """
        category_metrics = defaultdict(lambda: {'scores': [], 'labels': []})
        
        for pair, score, label in zip(self.labeled_pairs, scores, labels):
            if pair['label'] == 'skip':
                continue
            
            category = pair['category']
            category_metrics[category]['scores'].append(score)
            category_metrics[category]['labels'].append(label)
        
        results = {}
        for category, data in category_metrics.items():
            metrics = self.compute_metrics(
                data['scores'],
                data['labels'],
                optimal_threshold
            )
            results[category] = metrics
        
        return results
    
    def run_analysis(self, output_dir: str = '.'):
        """
        Run complete ROC analysis
        
        Args:
            output_dir: Directory for output files
        """
        logger.info("Starting ROC analysis...")
        
        # Load pairs
        scores, labels = self.load_pairs()
        
        # Sweep thresholds
        sweep_results = self.sweep_thresholds(scores, labels)
        
        # Find optimal threshold
        optimal = self.find_optimal_threshold(sweep_results, min_precision=0.95)
        
        # Category breakdown
        category_breakdown = self.compute_category_breakdown(
            scores,
            labels,
            optimal['threshold']
        )
        
        # Store results
        self.results = {
            'sweep_results': sweep_results,
            'optimal_threshold': optimal,
            'category_breakdown': category_breakdown,
            'dataset_stats': {
                'total_pairs': len(scores),
                'positive_pairs': sum(labels),
                'negative_pairs': len(labels) - sum(labels),
                'positive_ratio': sum(labels) / len(labels)
            }
        }
        
        # Plot ROC curve
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        
        self.plot_roc_curve(sweep_results, str(output_path / 'roc_curve.png'))
        self.plot_precision_recall(sweep_results, str(output_path / 'precision_recall.png'))
        
        # Save results
        results_file = output_path / 'roc_results.json'
        with open(results_file, 'w') as f:
            json.dump(self.results, f, indent=2)
        logger.info(f"Saved results to {results_file}")
        
        # Print summary
        self.print_summary()
    
    def print_summary(self):
        """Print analysis summary"""
        print("\n" + "="*80)
        print("ROC ANALYSIS SUMMARY")
        print("="*80)
        
        optimal = self.results['optimal_threshold']
        print(f"\nOptimal Threshold: {optimal['threshold']:.3f}")
        print(f"  Precision: {optimal['precision']:.3f} (target: ≥0.95)")
        print(f"  Recall:    {optimal['recall']:.3f}")
        print(f"  F1 Score:  {optimal['f1']:.3f}")
        print(f"  FPR:       {optimal['fpr']:.3f}")
        
        print("\nConfusion Matrix:")
        print(f"  TP: {optimal['tp']}  FP: {optimal['fp']}")
        print(f"  FN: {optimal['fn']}  TN: {optimal['tn']}")
        
        print("\nCategory Breakdown:")
        for category, metrics in self.results['category_breakdown'].items():
            print(f"  {category}:")
            print(f"    Precision: {metrics['precision']:.3f}")
            print(f"    Recall:    {metrics['recall']:.3f}")
            print(f"    F1:        {metrics['f1']:.3f}")
        
        print("\nDataset Stats:")
        stats = self.results['dataset_stats']
        print(f"  Total pairs: {stats['total_pairs']}")
        print(f"  Positive:    {stats['positive_pairs']} ({stats['positive_ratio']*100:.1f}%)")
        print(f"  Negative:    {stats['negative_pairs']} ({(1-stats['positive_ratio'])*100:.1f}%)")
        
        print("="*80)


def main():
    parser = argparse.ArgumentParser(description='Compute ROC curves and optimal thresholds')
    parser.add_argument('--input', required=True, help='Input labeled pairs JSON')
    parser.add_argument('--output-dir', default='.', help='Output directory')
    parser.add_argument('--min-precision', type=float, default=0.95, help='Min precision target')
    
    args = parser.parse_args()
    
    # Load labeled pairs
    with open(args.input, 'r') as f:
        labeled_pairs = json.load(f)
    
    logger.info(f"Loaded {len(labeled_pairs)} labeled pairs")
    
    # Create computer
    computer = ROCComputer(labeled_pairs)
    
    # Run analysis
    computer.run_analysis(output_dir=args.output_dir)


if __name__ == '__main__':
    main()

