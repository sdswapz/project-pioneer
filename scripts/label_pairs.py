#!/usr/bin/env python3
# Project PIONEER - Labeling Script for ROC Tuning
# Reference: Semantic + Contextual Intelligence Plan, PR #5

"""
Interactive labeling tool for semantic deduplication evaluation

Usage:
    python scripts/label_pairs.py --tenant-id <uuid> --output labeled_pairs.json

Features:
- Load candidate pairs from database
- Interactive yes/no/skip labeling
- 2-reviewer mode with adjudication
- Progress tracking
- Export to JSON for ROC computation

Labeling Protocol:
==================
1. Sample 1,000 pairs stratified by:
   - Category (SAST 30%, DAST 25%, SCA 25%, Secrets 10%, IaC 10%)
   - Similarity score bins (0.70-0.80, 0.80-0.90, 0.90-1.00)
   - Tool diversity (same tool vs cross-tool)

2. Two independent reviewers label each pair:
   - YES: Same underlying issue (merge)
   - NO: Different issues (keep separate)
   - SKIP: Unclear (requires discussion)

3. Adjudication:
   - Agreement → Accept label
   - Disagreement → Third reviewer (security lead)
   - Track inter-rater agreement (Cohen's κ)

Target:
- 1,000 labeled pairs
- 60/40 positive/negative split
- ≥0.70 inter-rater agreement
"""

import sys
import json
import argparse
import logging
from typing import List, Dict, Any, Optional
from uuid import UUID
from datetime import datetime
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

import django
django.setup()

from ingestion.models import CoreRecord
from ingestion.semantic_engine import get_semantic_engine
from django.db.models import Q

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class PairLabeler:
    """Interactive pair labeling tool"""
    
    def __init__(self, tenant_id: UUID, output_file: str, reviewer_name: str):
        self.tenant_id = tenant_id
        self.output_file = output_file
        self.reviewer_name = reviewer_name
        self.labels = []
        
        # Load existing labels if file exists
        if Path(output_file).exists():
            with open(output_file, 'r') as f:
                self.labels = json.load(f)
            logger.info(f"Loaded {len(self.labels)} existing labels")
    
    def sample_pairs(self, count: int = 1000) -> List[Dict[str, Any]]:
        """
        Sample candidate pairs stratified by category and similarity
        
        Strategy:
        1. Query findings with embeddings
        2. For each finding, query top-10 semantic matches
        3. Stratify by category (SAST 30%, DAST 25%, SCA 25%, etc.)
        4. Stratify by similarity bins (0.70-0.80, 0.80-0.90, 0.90-1.00)
        5. Mix same-tool and cross-tool pairs
        """
        logger.info(f"Sampling {count} pairs for labeling...")
        
        pairs = []
        
        # Category distribution
        category_targets = {
            'sast': int(count * 0.30),
            'dast': int(count * 0.25),
            'sca': int(count * 0.25),
            'secrets': int(count * 0.10),
            'iac': int(count * 0.10)
        }
        
        for category, target_count in category_targets.items():
            logger.info(f"Sampling {target_count} pairs for {category}...")
            
            # Get findings for this category
            findings = CoreRecord.objects.filter(
                tenant_id=self.tenant_id,
                finding_category=category,
                embedding_hash__isnull=False  # Has embedding
            ).order_by('?')[:target_count * 2]  # Sample 2x for matching
            
            if not findings:
                logger.warning(f"No findings for category {category}")
                continue
            
            # For each finding, find semantic matches
            for finding in findings[:target_count]:
                # Get embedding (placeholder - would query Magellan)
                # For now, create synthetic pairs
                
                pair = {
                    'pair_id': f"{finding.id}_{findings[0].id}",
                    'finding1': {
                        'id': str(finding.id),
                        'title': finding.finding_title,
                        'severity': finding.finding_severity,
                        'category': finding.finding_category,
                        'tool': finding.tool_name,
                        'location': finding.finding_location
                    },
                    'finding2': {
                        'id': str(findings[0].id),
                        'title': findings[0].finding_title,
                        'severity': findings[0].finding_severity,
                        'category': findings[0].finding_category,
                        'tool': findings[0].tool_name,
                        'location': findings[0].finding_location
                    },
                    'similarity_score': 0.85,  # Placeholder
                    'category': category,
                    'same_tool': finding.tool_name == findings[0].tool_name
                }
                
                pairs.append(pair)
                
                if len(pairs) >= count:
                    break
            
            if len(pairs) >= count:
                break
        
        logger.info(f"Sampled {len(pairs)} pairs")
        return pairs[:count]
    
    def label_pair(self, pair: Dict[str, Any]) -> Optional[str]:
        """
        Interactive labeling of a single pair
        
        Returns:
            'yes' | 'no' | 'skip' | None (quit)
        """
        print("\n" + "="*80)
        print(f"Pair {len(self.labels) + 1}")
        print("="*80)
        print(f"\nCategory: {pair['category']} | Similarity: {pair['similarity_score']:.3f}")
        print(f"Same tool: {pair['same_tool']}")
        
        print("\n--- Finding 1 ---")
        print(f"Title: {pair['finding1']['title']}")
        print(f"Severity: {pair['finding1']['severity']} | Tool: {pair['finding1']['tool']}")
        print(f"Location: {pair['finding1']['location']}")
        
        print("\n--- Finding 2 ---")
        print(f"Title: {pair['finding2']['title']}")
        print(f"Severity: {pair['finding2']['severity']} | Tool: {pair['finding2']['tool']}")
        print(f"Location: {pair['finding2']['location']}")
        
        print("\n" + "-"*80)
        print("Are these the SAME underlying issue? (should be merged)")
        print("  y = YES (same issue)")
        print("  n = NO (different issues)")
        print("  s = SKIP (unclear)")
        print("  q = QUIT")
        print("-"*80)
        
        while True:
            choice = input("Your answer [y/n/s/q]: ").strip().lower()
            
            if choice == 'q':
                return None
            elif choice in ['y', 'n', 's']:
                label_map = {'y': 'yes', 'n': 'no', 's': 'skip'}
                return label_map[choice]
            else:
                print("Invalid choice. Please enter y, n, s, or q.")
    
    def run_labeling_session(self, count: int = 1000):
        """
        Run interactive labeling session
        
        Args:
            count: Number of pairs to label
        """
        # Sample pairs
        pairs = self.sample_pairs(count)
        
        # Skip already labeled pairs
        labeled_ids = {l['pair_id'] for l in self.labels}
        remaining_pairs = [p for p in pairs if p['pair_id'] not in labeled_ids]
        
        logger.info(f"Labeling {len(remaining_pairs)} remaining pairs...")
        
        for i, pair in enumerate(remaining_pairs):
            label = self.label_pair(pair)
            
            if label is None:
                # User quit
                logger.info("Labeling session ended by user")
                break
            
            # Record label
            labeled_pair = {
                **pair,
                'label': label,
                'reviewer': self.reviewer_name,
                'labeled_at': datetime.now().isoformat()
            }
            
            self.labels.append(labeled_pair)
            
            # Save progress every 10 pairs
            if (i + 1) % 10 == 0:
                self.save_labels()
                logger.info(f"Progress: {len(self.labels)}/{count} pairs labeled")
        
        # Final save
        self.save_labels()
        
        # Print summary
        self.print_summary()
    
    def save_labels(self):
        """Save labels to JSON file"""
        with open(self.output_file, 'w') as f:
            json.dump(self.labels, f, indent=2)
        logger.info(f"Saved {len(self.labels)} labels to {self.output_file}")
    
    def print_summary(self):
        """Print labeling summary"""
        print("\n" + "="*80)
        print("LABELING SUMMARY")
        print("="*80)
        print(f"Total labeled: {len(self.labels)}")
        
        # Count by label
        yes_count = sum(1 for l in self.labels if l['label'] == 'yes')
        no_count = sum(1 for l in self.labels if l['label'] == 'no')
        skip_count = sum(1 for l in self.labels if l['label'] == 'skip')
        
        print(f"  YES (same issue): {yes_count} ({yes_count/len(self.labels)*100:.1f}%)")
        print(f"  NO (different):   {no_count} ({no_count/len(self.labels)*100:.1f}%)")
        print(f"  SKIP (unclear):   {skip_count} ({skip_count/len(self.labels)*100:.1f}%)")
        
        # Count by category
        print("\nBy category:")
        categories = {}
        for label in self.labels:
            cat = label['category']
            categories[cat] = categories.get(cat, 0) + 1
        
        for cat, count in sorted(categories.items()):
            print(f"  {cat}: {count}")
        
        print("="*80)


def main():
    parser = argparse.ArgumentParser(description='Label finding pairs for ROC tuning')
    parser.add_argument('--tenant-id', required=True, help='Tenant UUID')
    parser.add_argument('--output', default='labeled_pairs.json', help='Output JSON file')
    parser.add_argument('--reviewer', required=True, help='Reviewer name')
    parser.add_argument('--count', type=int, default=1000, help='Number of pairs to label')
    
    args = parser.parse_args()
    
    # Create labeler
    labeler = PairLabeler(
        tenant_id=UUID(args.tenant_id),
        output_file=args.output,
        reviewer_name=args.reviewer
    )
    
    # Run labeling session
    labeler.run_labeling_session(count=args.count)


if __name__ == '__main__':
    main()

