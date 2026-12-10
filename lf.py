from locust import HttpUser, task, between
class U(HttpUser):
    wait_time = between(0.5, 1.5)
    @task(3)
    def home(self): self.client.get("/")
    @task(3)
    def search(self): self.client.get("/search?q=матриця")
    @task(2)
    def title(self): self.client.get("/title/movie/603")
