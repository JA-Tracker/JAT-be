from django.core.management.base import BaseCommand

from app.utils.onlinejobs import MAX_PAGES, crawl, prune


class Command(BaseCommand):
    help = 'Read the newest OnlineJobs.ph jobs for personal use. Run it a few times a day, not more.'

    def add_arguments(self, parser):
        parser.add_argument('--pages', type=int, default=3, help=f'Search pages to read, 30 jobs each (max {MAX_PAGES})')

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f'{crawl(options["pages"])} jobs saved'))
        self.stdout.write(f'Pruned {prune()} old jobs')
