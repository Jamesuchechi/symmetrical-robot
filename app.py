import os
import json
from flask import Flask, render_template, request, redirect, url_for, flash, abort
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_admin import Admin
from flask_admin.contrib.sqla import ModelView
from flask_mail import Mail, Message
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from dotenv import load_dotenv
from apscheduler.schedulers.background import BackgroundScheduler
import requests
from datetime import datetime
from models import db, Project, Skill, ContactMessage, SocialMedia, About
from flask_admin.form import SecureForm
from flask_wtf.csrf import CSRFProtect
from flask_admin.form.upload import ImageUploadField
from forms import LoginForm

load_dotenv()

# Where files will be stored (absolute)
UPLOAD_DIR = os.path.join(os.path.dirname(__file__), 'static', 'images')
os.makedirs(UPLOAD_DIR, exist_ok=True)


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(128), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class SecureModelView(ModelView):
    # Use Flask-WTF SecureForm so admin forms have csrf_token
    form_base_class = SecureForm

    def is_accessible(self):
        return current_user.is_authenticated

    def inaccessible_callback(self, name, **kwargs):
        return redirect(url_for('login'))

    def _handle_view(self, name, **kwargs):
        if not self.is_accessible():
            return redirect(url_for('login', next=request.url))


def allowed_file(filename):
    ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


class AboutAdmin(SecureModelView):
    column_labels = dict(text="Bio Text", image="Profile Image")
    form_columns = ('text', 'image')
    
    # Use form_extra_fields instead of form_overrides for ImageUploadField
    form_extra_fields = {
        'image': ImageUploadField(
            'Profile Image',
            base_path=UPLOAD_DIR,
            url_relative_path='images/',
            allowed_extensions=['jpg', 'jpeg', 'png', 'gif'],
            thumbnail_size=(100, 100, True),
            max_size=(4 * 1024 * 1024, 4 * 1024 * 1024)  # 4MB max
        )
    }

    # Custom template for the edit view
    edit_template = 'admin/edit_about.html'
    
    # Handle the image path storage correctly
    def on_model_change(self, form, model, is_created):
        print(f"DEBUG: Model change - is_created: {is_created}")
        print(f"DEBUG: Form data keys: {list(form.data.keys())}")
        
        # Check if image field has data (new file uploaded)
        if hasattr(form.image, 'data') and form.image.data:
            if hasattr(form.image.data, 'filename'):
                filename = secure_filename(form.image.data.filename)
                model.image = filename
                print(f"DEBUG: New image filename set: {filename}")
            else:
                print(f"DEBUG: Image data type: {type(form.image.data)}")
        else:
            print("DEBUG: No new image uploaded")
            
        # If editing existing record and no new image, preserve existing image
        if not is_created and not form.image.data:
            existing = About.query.get(model.id)
            if existing and existing.image:
                model.image = existing.image
                print(f"DEBUG: Preserving existing image: {existing.image}")

    def on_form_prefill(self, form, id):
        # Pre-fill the form with existing data
        about = About.query.get(id)
        if about:
            form.text.data = about.text
            print(f"DEBUG: Pre-filled text: {about.text}")

    @staticmethod
    def _list_thumbnail(view, context, model, name):
        if not model.image:
            return ''
        return f'<img src="/static/images/{model.image}" style="max-height:60px;">'

    column_formatters = {
        'image': _list_thumbnail
    }


def create_app():
    app = Flask(__name__, static_folder='static', template_folder='templates')

    app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key')
    app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///portfolio.db')
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    app.config['NEWS_API_KEY'] = os.environ.get('NEWS_API_KEY')
    app.config['UPLOAD_FOLDER'] = UPLOAD_DIR
    app.config['MAX_CONTENT_LENGTH'] = 4 * 1024 * 1024
    app.config['MAIL_SERVER'] = 'smtp.gmail.com'
    app.config['MAIL_PORT'] = 587
    app.config['MAIL_USE_TLS'] = True
    app.config['MAIL_USERNAME'] = os.environ.get('MAIL_USERNAME')
    app.config['MAIL_PASSWORD'] = os.environ.get('MAIL_PASSWORD')
    app.config['MAIL_DEFAULT_SENDER'] = os.environ.get('MAIL_DEFAULT_SENDER', app.config['MAIL_USERNAME'])
    app.config['WTF_CSRF_ENABLED'] = True

    # Enable CSRF protection
    csrf = CSRFProtect(app)

    db.init_app(app)
    migrate = Migrate(app, db)
    mail = Mail(app)
    login_manager = LoginManager(app)
    login_manager.login_view = "login"

    app.config['BLOG_CACHE'] = []

    def fetch_tech_news():
        api_key = app.config['NEWS_API_KEY']
        if not api_key:
            print("NewsAPI key not found in environment variables.")
            return

        url = f"https://newsapi.org/v2/everything?q=technology+OR+coding+OR+innovation&apiKey={api_key}&language=en&sortBy=publishedAt&pageSize=5"
        try:
            response = requests.get(url)
            response.raise_for_status()
            data = response.json()
            articles = data.get('articles', [])
            app.config['BLOG_CACHE'] = [
                {
                    'title': article['title'],
                    'content': article.get('description', 'No description available.'),
                    'url': article['url'],
                    'published_at': article.get('publishedAt'),
                    'source': article['source']['name']
                } for article in articles
            ]
            print("Tech news fetched successfully!")
        except Exception as e:
            print(f"Failed to fetch tech news: {e}")

    scheduler = BackgroundScheduler()
    scheduler.add_job(fetch_tech_news, 'interval', hours=3)
    scheduler.start()

    fetch_tech_news()

    @app.cli.command("create-admin")
    def create_admin():
        username = os.getenv("ADMIN_USERNAME", "Jamesuchechi")
        password = os.getenv("ADMIN_PASSWORD", "admin123")
        if User.query.filter_by(username=username).first():
            print(f"❌ User '{username}' already exists.")
        else:
            user = User(username=username)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            print(f"✅ Admin user '{username}' created successfully!")

    admin = Admin(app, name='Portfolio Admin', template_mode='bootstrap4')
    admin.add_view(SecureModelView(Project, db.session))
    admin.add_view(SecureModelView(Skill, db.session))
    admin.add_view(SecureModelView(ContactMessage, db.session))
    admin.add_view(SecureModelView(SocialMedia, db.session))
    admin.add_view(AboutAdmin(About, db.session))

    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(int(user_id))

    @app.route('/')
    def index():
        projects = Project.query.order_by(Project.created_at.desc()).limit(5).all()
        social_media = SocialMedia.query.all()
        tech_news = app.config['BLOG_CACHE']
        about = About.query.first()
        return render_template('index.html', projects=projects, social_media=social_media, tech_news=tech_news, about=about, year=datetime.now().year)

    @app.route('/projects')
    def projects_list():
        projects = Project.query.order_by(Project.created_at.desc()).all()
        social_media = SocialMedia.query.all()
        return render_template('projects.html', projects=projects, social_media=social_media)

    @app.route('/projects/<slug>')
    def project_detail(slug):
        project = Project.query.filter_by(slug=slug).first()
        if not project:
            abort(404)
        social_media = SocialMedia.query.all()
        return render_template('project_detail.html', project=project, social_media=social_media)

    @app.route('/skills')
    def skills():
        skills = Skill.query.all()
        social_media = SocialMedia.query.all()
        return render_template('skills.html', skills=skills, social_media=social_media)

    @app.route('/about')
    def about():
        about = About.query.first()
        social_media = SocialMedia.query.all()
        return render_template('about.html', about=about, social_media=social_media)

    @app.route('/contact', methods=['GET', 'POST'])
    def contact():
        social_media = SocialMedia.query.all()
        if request.method == 'POST':
            name = request.form.get('name')
            email = request.form.get('email')
            phone = request.form.get('phone')
            message_text = request.form.get('message')
            if not name or not email or not message_text:
                flash('Please fill all required fields.', 'danger')
                return redirect(url_for('contact'))
            cm = ContactMessage(name=name, email=email, phone=phone, message=message_text)
            db.session.add(cm)
            db.session.commit()
            try:
                msg = Message(subject=f"Portfolio Contact: {name}",
                              recipients=[app.config['MAIL_USERNAME']],
                              body=f"From: {name}\nEmail: {email}\nPhone: {phone}\n\nMessage:\n{message_text}")
                mail.send(msg)
            except Exception as e:
                print("Email failed:", e)
            flash('Thanks — your message was sent!', 'success')
            return redirect(url_for('contact'))
        return render_template('contact.html', social_media=social_media)

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        form = LoginForm()
        if form.validate_on_submit():
            username = form.username.data
            password = form.password.data
            user = User.query.filter_by(username=username).first()
            if user and user.check_password(password):
                login_user(user)
                flash("Login successful!", "success")
                return redirect(url_for("admin.index"))
            flash("Invalid username or password", "danger")
        return render_template("login.html", form=form)

    @app.route('/logout')
    @login_required
    def logout():
        logout_user()
        flash('Logged out.', 'info')
        return redirect(url_for('login'))

    @app.route('/admin/about/remove-image', methods=['POST'])
    @login_required
    def remove_about_image():
        about = About.query.first()
        if about and about.image:
            # Remove the image file
            image_path = os.path.join(app.config['UPLOAD_FOLDER'], about.image)
            if os.path.exists(image_path):
                os.remove(image_path)
            
            # Remove image reference from database
            about.image = None
            db.session.commit()
            flash('Image removed successfully!', 'success')
        else:
            flash('No image to remove.', 'warning')
        
        return redirect(url_for('admin.index'))
    
    @app.route('/debug/about')
    @login_required
    def debug_about():
        about = About.query.first()
        return f"""
        <h1>About Debug Info</h1>
        <p>ID: {about.id if about else 'None'}</p>
        <p>Text: {about.text if about else 'None'}</p>
        <p>Image: {about.image if about else 'None'}</p>
        <p>Upload Dir: {UPLOAD_DIR}</p>
        <p>Files in upload dir: {os.listdir(UPLOAD_DIR) if os.path.exists(UPLOAD_DIR) else 'Directory not found'}</p>
        <a href="/">Go Home</a>
        """

    @app.errorhandler(404)
    def not_found(e):
        social_media = SocialMedia.query.all()
        return render_template('404.html', social_media=social_media), 404

    return app


if __name__ == '__main__':
    app = create_app()
    # ensure DB and upload dir exist
    with app.app_context():
        os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
        db.create_all()
    app.run(debug=True)