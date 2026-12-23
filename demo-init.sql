-- 전용 볼륨 최초 생성 시에만 실행한다. 일반 DB 마이그레이션에는 포함되지 않는다.
CREATE ROLE pcb_demo LOGIN;
GRANT CREATE ON SCHEMA public TO pcb_demo;
CREATE TABLE public.demo_state (
    singleton boolean PRIMARY KEY CHECK (singleton),
    seeded boolean NOT NULL
);
INSERT INTO public.demo_state VALUES (true, false);
GRANT SELECT, UPDATE ON public.demo_state TO pcb_demo;
