"""
Main Flask application for feelnet - Sentiment Analysis Tool.

Provides both web interface and REST API for sentiment analysis.
"""

import os
import json
import logging
from datetime import datetime
from flask import Flask, request, jsonify, render_template, flash, redirect, url_for, send_file, Response
from flask_cors import CORS
import sqlite3
from typing import Dict, List

# Import feelnet modules
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

try:
    from src import SentimentAnalyzer, ScraperFactory, TextPreprocessor
    from src.analyzers.sentiment_analyzer import SentimentResult
except ImportError as e:
    print(f"Import error: {e}")
    print("Please ensure all dependencies are installed: pip install -r requirements.txt")
    sys.exit(1)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Initialize Flask app
app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY', 'feelnet-secret-key-change-in-production')
CORS(app)

# Initialize feelnet components
analyzer = SentimentAnalyzer(method="ensemble")
scraper_factory = ScraperFactory()
preprocessor = TextPreprocessor()

# Database setup
DATABASE = 'data/feelnet.db'


def init_database():
    """Initialize SQLite database for storing analysis results."""
    os.makedirs('data', exist_ok=True)
    
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    
    # Create analysis results table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS analysis_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL,
            sentiment TEXT NOT NULL,
            confidence REAL NOT NULL,
            scores TEXT NOT NULL,
            method TEXT NOT NULL,
            processing_time REAL NOT NULL,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            source_url TEXT,
            platform TEXT
        )
    ''')
    
    # Create scraped reviews table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS scraped_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL,
            rating REAL,
            author TEXT,
            date TEXT,
            title TEXT,
            helpful_votes INTEGER,
            verified BOOLEAN,
            source_url TEXT NOT NULL,
            platform TEXT NOT NULL,
            scraped_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    conn.commit()
    conn.close()


# Ensure the database exists in all run modes (dev, prod, WSGI)
try:
    init_database()
except Exception as e:
    logger.error(f"Database initialization failed: {e}")


def save_analysis_result(result: SentimentResult, source_url: str = None, platform: str = None):
    """Save analysis result to database."""
    try:
        conn = sqlite3.connect(DATABASE)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO analysis_history 
            (text, sentiment, confidence, scores, method, processing_time, source_url, platform)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            result.text,
            result.sentiment.value,
            result.confidence,
            json.dumps(result.scores),
            result.method,
            result.processing_time,
            source_url,
            platform
        ))
        
        conn.commit()
        conn.close()
        
    except Exception as e:
        logger.error(f"Error saving analysis result: {e}")


# Web Routes
@app.route('/')
def index():
    """Main page with sentiment analysis interface."""
    return render_template('index.html')


@app.route('/analyze', methods=['POST'])
def analyze_text():
    """Analyze sentiment of submitted text."""
    try:
        text = request.form.get('text', '').strip()
        method = request.form.get('method', 'ensemble')
        
        if not text:
            flash('Please enter some text to analyze.', 'error')
            return redirect(url_for('index'))
        
        # Create analyzer with specified method
        temp_analyzer = SentimentAnalyzer(method=method)
        result = temp_analyzer.analyze(text)
        
        # Save result to database
        save_analysis_result(result)
        
        return render_template('result.html', result=result)
        
    except Exception as e:
        logger.error(f"Error in text analysis: {e}")
        flash(f'Error analyzing text: {str(e)}', 'error')
        return redirect(url_for('index'))


@app.route('/scrape')
def scrape_reviews():
    """Scrape and analyze reviews from supported platforms."""
    supported_platforms = scraper_factory.get_supported_platforms()
    return render_template('scrape.html', platforms=supported_platforms)

@app.route('/scrape/submit', methods=['POST'])
def scrape_submit():
    """Handle scraping form submission and display results."""
    url = request.form.get('url', '').strip()
    max_reviews = int(request.form.get('max_reviews', 25))
    analyze_flag = bool(request.form.get('analyze_sentiment'))
    if not url:
        flash('Please provide a URL.', 'error')
        return redirect(url_for('scrape_reviews'))

    scraper = scraper_factory.get_scraper_by_url(url)
    if scraper is None:
        flash('URL not supported for scraping.', 'error')
        return redirect(url_for('scrape_reviews'))
    try:
        reviews = scraper.scrape_reviews(url, max_reviews=max_reviews)
        # Save scraped reviews for history/analytics
        save_scraped_reviews(reviews)
    except Exception as e:
        logger.error(f"Scraping failed: {e}")
        flash('Scraping failed. Please try again later.', 'error')
        return redirect(url_for('scrape_reviews'))

    results = []
    sentiment_results: List[SentimentResult] = []
    if analyze_flag:
        for rev in reviews:
            res = analyzer.analyze(rev.text)
            sentiment_results.append(res)
            results.append({'review': rev, 'sentiment': res})
    stats = analyzer.get_statistics(sentiment_results) if sentiment_results else {}
    return render_template('scrape_results.html', url=url, results=results, stats=stats)


@app.route('/history')
def analysis_history():
    """View analysis history."""
    try:
        conn = sqlite3.connect(DATABASE)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT * FROM analysis_history 
            ORDER BY timestamp DESC 
            LIMIT 100
        ''')
        
        rows = cursor.fetchall()
        conn.close()
        
        # Convert rows to simple objects so Jinja can use dot notation
        import types, json as _json
        history = []
        for row in rows:
            obj_dict = {
                'id': row[0],
                'text': row[1],
                'sentiment': row[2],
                'confidence': row[3],
                'scores': _json.loads(row[4]) if row[4] else {},
                'method': row[5],
                'processing_time': row[6],
                'timestamp': row[7],
                'source_url': row[8],
                'platform': row[9],
            }
            history.append(types.SimpleNamespace(**obj_dict))
        
        return render_template('history.html', history=history)
        
    except Exception as e:
        logger.error(f"Error fetching history: {e}")
        flash(f'Error loading history: {str(e)}', 'error')
        return redirect(url_for('index'))


@app.route('/history/clear', methods=['POST'])
def clear_history():
    """Clear analysis history."""
    try:
        conn = sqlite3.connect(DATABASE)
        cursor = conn.cursor()
        cursor.execute('DELETE FROM analysis_history')
        conn.commit()
        conn.close()
        flash('Analysis history cleared.', 'success')
    except Exception as e:
        logger.error(f"Error clearing history: {e}")
        flash('Failed to clear history.', 'error')
    return redirect(url_for('analysis_history'))


@app.route('/history/export.csv')
def export_history_csv():
    """Export analysis history as CSV."""
    try:
        conn = sqlite3.connect(DATABASE)
        cursor = conn.cursor()
        cursor.execute('''
            SELECT timestamp, method, sentiment, confidence, text 
            FROM analysis_history 
            ORDER BY timestamp DESC
        ''')
        rows = cursor.fetchall()
        conn.close()
        
        def _to_csv_line(values: List[str]) -> str:
            import csv
            from io import StringIO
            sio = StringIO()
            writer = csv.writer(sio)
            writer.writerow(values)
            return sio.getvalue()
        
        # Stream CSV response
        def generate():
            yield _to_csv_line(['timestamp', 'method', 'sentiment', 'confidence', 'text'])
            for r in rows:
                yield _to_csv_line([r[0], r[1], r[2], f"{r[3]:.4f}", r[4]])
        
        headers = {
            'Content-Disposition': 'attachment; filename="analysis_history.csv"'
        }
        return Response(generate(), mimetype='text/csv', headers=headers)
    except Exception as e:
        logger.error(f"Error exporting history: {e}")
        flash('Failed to export history.', 'error')
        return redirect(url_for('analysis_history'))


@app.route('/dashboard')
def dashboard():
    """Analytics dashboard."""
    try:
        conn = sqlite3.connect(DATABASE)
        cursor = conn.cursor()
        
        # Get sentiment distribution
        cursor.execute('''
            SELECT sentiment, COUNT(*) as count 
            FROM analysis_history 
            GROUP BY sentiment
        ''')
        sentiment_dist = dict(cursor.fetchall())
        
        # Average confidence
        cursor.execute('''
            SELECT AVG(confidence) FROM analysis_history
        ''')
        avg_conf_row = cursor.fetchone()
        avg_confidence = float(avg_conf_row[0]) if avg_conf_row and avg_conf_row[0] is not None else 0.0
        
        # Recent activity (last 30 days)
        cursor.execute('''
            SELECT DATE(timestamp) as date, COUNT(*) as count 
            FROM analysis_history 
            WHERE timestamp >= datetime('now', '-30 days')
            GROUP BY DATE(timestamp)
            ORDER BY date ASC
        ''')
        activity = cursor.fetchall()
        
        # This week count (last 7 days)
        cursor.execute('''
            SELECT COUNT(*) FROM analysis_history 
            WHERE timestamp >= datetime('now', '-7 days')
        ''')
        week_count_row = cursor.fetchone()
        this_week_count = int(week_count_row[0]) if week_count_row and week_count_row[0] is not None else 0
        
        conn.close()
        
        # Calculate stats for template
        total_analyses = sum(sentiment_dist.values()) if sentiment_dist else 0
        stats = {
            'total_analyses': total_analyses,
            'positive_count': sentiment_dist.get('positive', 0),
            'negative_count': sentiment_dist.get('negative', 0),
            'neutral_count': sentiment_dist.get('neutral', 0),
            'avg_confidence': avg_confidence,
            'most_common': max(sentiment_dist, key=sentiment_dist.get) if sentiment_dist else 'neutral',
            'this_week_count': this_week_count,
            'activity': activity
        }
        
        return render_template('dashboard.html', stats=stats)
        
    except Exception as e:
        logger.error(f"Error loading dashboard: {e}")
        flash(f'Error loading dashboard: {str(e)}', 'error')
        return redirect(url_for('index'))


# API Routes
@app.route('/api/analyze', methods=['POST'])
def api_analyze():
    """API endpoint for sentiment analysis."""
    try:
        data = request.get_json()
        
        if not data or 'text' not in data:
            return jsonify({'error': 'Text is required'}), 400
        
        text = data['text']
        method = data.get('method', 'ensemble')
        
        # Create analyzer with specified method
        temp_analyzer = SentimentAnalyzer(method=method)
        result = temp_analyzer.analyze(text)
        
        # Save result
        save_analysis_result(result)
        
        return jsonify({
            'text': result.text,
            'sentiment': result.sentiment.value,
            'confidence': result.confidence,
            'scores': result.scores,
            'method': result.method,
            'processing_time': result.processing_time
        })
        
    except Exception as e:
        logger.error(f"API error: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/analyze/batch', methods=['POST'])
def api_analyze_batch():
    """API endpoint for batch sentiment analysis."""
    try:
        data = request.get_json()
        
        if not data or 'texts' not in data:
            return jsonify({'error': 'Texts array is required'}), 400
        
        texts = data['texts']
        method = data.get('method', 'ensemble')
        
        if not isinstance(texts, list):
            return jsonify({'error': 'Texts must be an array'}), 400
        
        # Create analyzer
        temp_analyzer = SentimentAnalyzer(method=method)
        results = temp_analyzer.analyze_batch(texts)
        
        # Save results
        for result in results:
            save_analysis_result(result)
        
        # Format response
        response_data = []
        for result in results:
            response_data.append({
                'text': result.text,
                'sentiment': result.sentiment.value,
                'confidence': result.confidence,
                'scores': result.scores,
                'processing_time': result.processing_time
            })
        
        # Include statistics
        stats = temp_analyzer.get_statistics(results)
        
        return jsonify({
            'results': response_data,
            'statistics': stats,
            'method': method
        })
        
    except Exception as e:
        logger.error(f"API batch error: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/scrape', methods=['POST'])
def api_scrape():
    """API endpoint for scraping and analyzing reviews."""
    try:
        data = request.get_json()
        
        if not data or 'url' not in data:
            return jsonify({'error': 'URL is required'}), 400
        
        url = data['url']
        max_reviews = data.get('max_reviews', 50)
        
        # Get appropriate scraper
        scraper = scraper_factory.get_scraper_by_url(url)
        if not scraper:
            return jsonify({'error': 'URL not supported'}), 400
        
        # Scrape reviews
        reviews = scraper.scrape_reviews(url, max_reviews=max_reviews)
        save_scraped_reviews(reviews)
        
        if not reviews:
            return jsonify({'error': 'No reviews found'}), 404
        
        # Analyze sentiment
        results = []
        sentiment_results: List[SentimentResult] = []
        for review in reviews:
            try:
                result = analyzer.analyze(review.text)
                save_analysis_result(result, source_url=url, platform=review.platform)
                sentiment_results.append(result)
                
                results.append({
                    'review': {
                        'text': review.text,
                        'rating': review.rating,
                        'author': review.author,
                        'date': review.date,
                        'title': review.title,
                        'platform': review.platform
                    },
                    'sentiment': {
                        'sentiment': result.sentiment.value,
                        'confidence': result.confidence,
                        'scores': result.scores
                    }
                })
            except Exception as e:
                logger.error(f"Error analyzing review: {e}")
                continue
        
        # Calculate statistics
        stats = analyzer.get_statistics(sentiment_results)
        
        return jsonify({
            'url': url,
            'total_reviews': len(reviews),
            'analyzed_reviews': len(results),
            'results': results,
            'statistics': stats
        })
        
    except Exception as e:
        logger.error(f"API scrape error: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/platforms')
def api_platforms():
    """API endpoint to get supported platforms."""
    try:
        platforms = scraper_factory.get_supported_platforms()
        info = scraper_factory.get_scraper_info()
        
        return jsonify({
            'supported_platforms': platforms,
            'scraper_info': info
        })
        
    except Exception as e:
        logger.error(f"API platforms error: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/history')
def api_history():
    """API endpoint to get analysis history as JSON."""
    try:
        conn = sqlite3.connect(DATABASE)
        cursor = conn.cursor()
        cursor.execute('''
            SELECT timestamp, method, sentiment, confidence, text, source_url, platform
            FROM analysis_history
            ORDER BY timestamp DESC
            LIMIT 500
        ''')
        rows = cursor.fetchall()
        conn.close()
        history = []
        for r in rows:
            history.append({
                'timestamp': r[0],
                'method': r[1],
                'sentiment': r[2],
                'confidence': r[3],
                'text': r[4],
                'source_url': r[5],
                'platform': r[6]
            })
        return jsonify({'history': history})
    except Exception as e:
        logger.error(f"API history error: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/health')
def api_health():
    """Health check endpoint."""
    return jsonify({
        'status': 'healthy',
        'version': '1.0.0',
        'timestamp': datetime.now().isoformat()
    })


if __name__ == '__main__':
    # Initialize database
    init_database()
    
    # Run Flask app
    port = int(os.getenv('PORT', 5000))
    debug = os.getenv('FLASK_DEBUG', 'False').lower() == 'true'
    
    logger.info(f"Starting feelnet server on port {port}")
    app.run(host='0.0.0.0', port=port, debug=debug) 